# VideoToolbox codec plugins on iOS 27.2 (software video codecs)

Goal: software H.264 / HEVC (and VP9) decoding and H.264 / HEVC encoding for iOS 27.2 on guacamole/hotdogg, which have
no Apple video hardware (AppleAVD / AppleAVE). Libraries (decided 2026-11-27): FFmpeg libavcodec (LGPL, own dylib) for
decoding, openh264 (BSD) for H.264 encoding, kvazaar (BSD-3) for HEVC encoding. No GPL code.

All addresses below are unslid iOS 27.2 (24B119) shared-cache addresses (`research/ios27.2/dsc-system`).

## How VideoToolbox finds codecs

VideoToolbox does not scan directories. `_vtLoadVideoDecodersGuts` (0x18ecafd34) and `_vtLoadVideoEncodersGuts`
(0x18ecb75c0) walk a fixed list and call `_vtTryToLoadVideoDecoder(path, symbol)` for each entry (the encoder list uses
the same helper):

```
handle = dlopen(path, RTLD_LOCAL);              /* the path is the Mach-O itself, not a bundle directory */
if (handle && (fn = dlsym(handle, symbol))) fn();
```

Two entries are Apple-internal sample codecs that do not exist on a customer system and are tried unconditionally
(no internal-build check; only the ProRes "-Dev" entry has one):

| path | register symbol |
|---|---|
| `/System/Library/VideoDecoders/ExampleIPB.videodecoder` | `ExampleIPBDecoderRegister` |
| `/System/Library/VideoEncoders/ExampleIPB.videoencoder` | `ExampleIPBEncoderRegister` |

Our plugins go there: arm64e dylibs (they load into arm64e processes: WebKit.GPU, videocodecd, mediaserverd, Camera,
Photos ...), PAC-lowered with `tools/pac/lower-macho.py`, ad-hoc signed, exporting that symbol. The register function
registers every codec the dylib provides.

Built-in software codecs already present (registered from the shared cache): `VCPAVCRegisterDecoder/Encoder`,
`VCPHEVCRegisterDecoder/Encoder` (Apple's VCP H.264/HEVC), `AV1RegisterDecoder/Encoder` (AV1SW), ProRes SW. Hardware
ones (`H264H*`, `HEVCH8`, `AVD`, `ave.videoencoder`) find no hardware here. HEVC *tile* compression
(`VTTileCompressionSession`, used by videocodecd for thumbnails) fails with -12908 (no encoder): videocodecd retries it
about 30 times a second.

## Registration (model: AV1SW, `_AV1RegisterDecoder` 0x2c5756344, once-body 0x2c5757364)

```
VTRegisterVideoDecoderWithInfo('av01', info, AV1Decoder_CreateInstance);
  info = { kVTVideoDecoder_IsHardwareAccelerated: kCFBooleanFalse,
           CFSTR("CMClassImplementationID"): CFSTR("com.apple.videotoolbox.videodecoder.av1.sw") }
VTRegisterVideoEncoderWithInfo(codec, info, AV1Encoder_CreateInstance);      /* once-body 0x2c59fd210 */
```

(The two CFStrings are 23 and 42 characters long, which is exactly those two strings.)

`VTRegisterVideoDecoderWithInfo(codecType, info, createInstance)` (read 2026-11-27) copies `info` and fills in what is
missing: `CMClassImplementationID` (absent: `com.apple.videotoolbox.videodecoder.anon-N`; present: a `.N` suffix is
appended), `kVTVideoDecoder_CodecTypeKey`, a name "Dynamically Registered %@ Video Decoder", `kVTVideoDecoderInfo_Rating`
= 0 with `CFDictionaryAddValue` (so a Rating the plugin puts in `info` stays), and `kVTVideoDecoder_AllowSandboxedDecode`
= false with `CFDictionarySetValue` (always false). Then `vtRegisterVideoDecoderInternal`; the registry is made once
(`vtCreateVideoDecoderRegistry`). Selection: `VTSelectAndCreateVideoDecoderInstance` (0x18e93d0a0) is a tail call of
`VTSelectAndCreateVideoDecoderInstanceInternal`, which (after `vtPopulateVideoDecoderRegistry`) asks the FigRegistry
for the decoders of the codec (`FigRegistryCopyFilteredItemList`) and sorts them with `vtSortRegistryItemsByRating`
(`CFArraySortValues`) before trying them in turn. Each registration is a FigRegistry item whose `CMMatchingInfo` is the
info dictionary (`vtRegisterVideoDecoderInternal`: CMClassID VideoDecoder, CMClassImplementationName/ID/Version,
FactoryFunctionHasSpecificationArgument). `vtSortRegistryItemsByRating` (read 2026-11-27) puts first, in this order of keys: `kVTVideoDecoder_IsPreferredInternalPlugin`
true; then by `IsExtensionKit` / `IsProWorkflowPlugin`; then the higher `kVTVideoDecoderInfo_Rating` (int32); then
`kVTVideoDecoder_IsHardwareAccelerated` true; then `IsAppExclusivePlugin`. VCPHEVC registers 'hvc1' with only
`{IsHardwareAccelerated: false}` (so Rating 0, VTRegisterVideoDecoderWithInfo's default); VCPAVC the same way. Our plugin
puts `kVTVideoDecoderInfo_Rating` = 100 (any value above 0) in its info and is tried first; VCP stays behind it as the
fallback when ours refuses a format (canAcceptFormatDescription / startSession error).

Encoder class slot 0x08, `startSession`, as AV1 uses it (0x2c59fb84c): x0 encoder, x1 session, x2 the dimensions
(logged "StartSession %dx%d"), x3 an optional CF object (retained when not NULL; to confirm: the encoder
specification dictionary).

## Instances

`XXX_CreateInstance(codecType, allocator, &instance)`:
`CMDerivedObjectCreate(allocator, &vtable, VTVideoDecoderGetClassID() /* or VTVideoEncoderGetClassID() */, &obj)`,
private state in `CMBaseObjectGetDerivedStorage(obj)`. Every slot below starts with that call; a NULL storage
pointer returns -12903 (0xffffcd99, kVTInvalidSessionErr).

vtable = `{ NULL, &baseClass, &decoderClass /* or encoderClass */ }`
(AV1 decoder 0x2ddcd8830 -> base 0x2ddcd87c8, class 0x2ddcd8768; encoder 0x2ddcdbf40 -> 0x2ddcdbf58, 0x2ddcdbfb8).

CMBaseClass (version 1), confirmed from AV1's code:

| offset | slot | signature |
|---|---|---|
| 0x00 | version | 1 |
| 0x08 | derivedStorageSize | AV1: 8 (a pointer to its C++ object) |
| 0x10 | equal | NULL |
| 0x18 | invalidate | `OSStatus (*)(CMBaseObjectRef)` |
| 0x20 | finalize | `void (*)(CMBaseObjectRef)` |
| 0x28 | copyDebugDescription | `CFStringRef (*)(CMBaseObjectRef)` |
| 0x30 | copyProperty | `OSStatus (*)(CMBaseObjectRef, CFStringRef key, CFAllocatorRef, void *valueOut)` (decoder: ThreadCount; encoder: Usage, ProfileLevel ...) |
| 0x38 | setProperty | `OSStatus (*)(CMBaseObjectRef, CFStringRef key, CFTypeRef value)` |
| 0x40.. | notificationBarrier, getProtocolVTable | NULL |

VTVideoDecoderClass (version 3), confirmed from AV1's code:

| offset | slot | signature |
|---|---|---|
| 0x08 | startSession | `OSStatus (*)(VTVideoDecoderRef, VTVideoDecoderSession, CMVideoFormatDescriptionRef)` |
| 0x10 | decodeFrame | `OSStatus (*)(VTVideoDecoderRef, VTVideoDecoderFrame, CMSampleBufferRef, VTDecodeFrameFlags, VTDecodeInfoFlags *)` |
| 0x18 | copySupportedPropertyDictionary | `OSStatus (*)(VTVideoDecoderRef, CFDictionaryRef *)` |
| 0x20 | setProperties | NULL in AV1 |
| 0x28 | copySerializableProperties | NULL in AV1 |
| 0x30 | canAcceptFormatDescription | `Boolean (*)(VTVideoDecoderRef, CMFormatDescriptionRef)` |
| 0x38 | finishDelayedFrames | `OSStatus (*)(VTVideoDecoderRef)` |
| 0x40 | (tile) start tile session | `(decoder, tileSession, formatDescription)`: leave NULL |
| 0x48 | (tile) decode tile | 7 arguments: leave NULL |
| 0x50 | (tile) finish delayed tiles | `(decoder)`: leave NULL |

VTVideoEncoderClass (version 3), from AV1's code:

| offset | slot | signature |
|---|---|---|
| 0x08 | startSession | `(VTVideoEncoderRef, VTEncoderSessionRef, CMVideoDimensions /* w, h packed in x2 */, x3 /* stored; to identify */)` logs "StartSession %dx%d" |
| 0x10 | encodeFrame | `(VTVideoEncoderRef, VTEncoderFrameToken, CVImageBufferRef, const CMTime *pts, const CMTime *duration, CFDictionaryRef frameProperties?)` (CMTime is 24 bytes: passed by pointer) |
| 0x18 | completeFrames | `(VTVideoEncoderRef, CMTime completeUntil)`: flushes |
| 0x20 | copySupportedPropertyDictionary | `(VTVideoEncoderRef, CFDictionaryRef *)` |
| 0x28.. | NULL | |

Callbacks, as read 2026-11-27: `VTDecoderSessionCreatePixelBuffer(session, CFAllocatorRef (NULL), CVPixelBufferRef *out)`
(three arguments: a tail call of `...WithOptions(session, x1, NULL, out)`), `VTDecoderSessionEmitDecodedFrame(session,
frame, OSStatus, VTDecodeInfoFlags, CVImageBufferRef)`, `VTDecoderSessionGetPixelBufferPool(session)`,
`VTDecoderSessionSetPixelBufferAttributes(session, CFDictionaryRef)`.

Callbacks into VideoToolbox (all exported): `VTDecoderSessionEmitDecodedFrame`, `VTDecoderSessionCreatePixelBuffer`,
`VTDecoderSessionGetPixelBufferPool`, `VTDecoderSessionSetPixelBufferAttributes`; `VTEncoderSessionEmitEncodedFrame`,
`VTEncoderSessionCreateVideoFormatDescription(FromHEVCParameterSets)`, `VTEncoderSessionSetPixelBufferAttributes`,
`VTEncoderSessionCreateCMBlockBuffer`.

## Still to do

1. Encoder startSession's fourth argument and encodeFrame's sixth: read from AV1's 0x2c59fb84c / 0x2c59fbaa0 bodies
   (and the arguments of the VTEncoderSession* / VTDecoderSession* callbacks from their prototypes in AV1's calls).
2. Decoder selection: ours loads after VCPAVC/VCPHEVC; find how VideoToolbox orders several decoders for one codec.
3. Plugin skeletons (userland/vtplugin/), then FFmpeg / openh264 / kvazaar builds for arm64e and PAC lowering.
