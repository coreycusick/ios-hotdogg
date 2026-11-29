# OnePlus 7T Pro 5G McLaren (hotdogg) — device notes

Second device for the iOS 27 / macOS 27 port, alongside the OnePlus 7 Pro (guacamole), which stays the working
reference. This repo was seeded from the ios-guacamole history (branches `ios27` and `macos27`) so fixes can be
merged or cherry-picked between the two.

## The phone
- Retail: OnePlus 7T Pro 5G McLaren, T-Mobile **HD1925**, 12 GB RAM, 256 GB UFS, SIM-unlocked, shipped on Android 12.
- SoC: SM8150 (Snapdragon 855+), Adreno 640: same as guacamole.
- Device tree (OnePlusOSS android_kernel_oneplus_sm8150, branch `SM8150_SDX50M_Q_10.0`, overlays
  `hotdogg-sdx55m-overlay-{dvt,pvt}.dts`): board-id **<8 2>** (guacamole <8 0>), project **19861**
  (guacamole 18821/18831), hw-id 51/52 (DVT) or 53/54 (PVT). Full comparison: `docs/hotdogg-vs-guacamole.txt`.

## Same as guacamole (our drivers should carry over)
- Panel: Samsung OnePlus DSC command-mode panel, 1440x3120, reset TLMM 6, TE TLMM 8, DCS brightness 1-1023.
- Touch: `sec-s6sy761` @0x48 on QUPv3 SE17 I2C, reset TLMM 54, IRQ TLMM 122, pm8150_l17. Only the touch
  project/calibration ID differs (19861).
- Haptics: AW8697 @0x5a (SE7), reset TLMM 116, IRQ TLMM 24; PM8150B LRA.
- PMIC/charger: PM8150/PM8150B/PM8150L/PM8009. Battery 4085 mAh (guacamole 4000).
- Cameras: same four sensor slots and CCI/CSIPHY wiring. Audio: WCD/WSA, same. Wi-Fi/BT: WCN3990 (ICNSS), same.
  Wi-Fi firmware runs on the SoC's own modem DSP (as on guacamole), not on the 5G modem.
- Boot splash region 0x9c000000 (0x2400000): same.

## Different
- **External 5G modem SDX55** on PCIe1/MHI (ESOC). Cellular (LTE and 5G) most likely goes through it; the SoC's
  modem region shrinks to 50 MB. Our kernel never starts PCIe1: the SDX55 stays off. Cellular is out of scope for
  now (no working SIM). Reference for later: OnePlus 8 / 8 Pro / 8T (SM8250 + SDX55).
- **Reserved memory** (modem/DSP block moved down):

  | node | guacamole | hotdogg |
  |---|---|---|
  | pil_adsp_mem | 0x8be00000 +0x01a00000 | 0x8be00000 +0x01e00000 |
  | pil_modem_mem | 0x8d800000 +0x09600000 | 0x8dc00000 +0x03200000 |
  | pil_video_mem | 0x96e00000 +0x00500000 | 0x90e00000 +0x00500000 |
  | pil_slpi_mem | 0x97300000 +0x01400000 | 0x91300000 +0x01500000 |
  | pil_ipa_fw / gsi / gpu | 0x98700000.. | 0x92800000.. |
  | pil_spss_mem | 0x98800000 +0x00100000 | 0x92900000 +0x00100000 |
  | pil_cdsp_mem | 0x98900000 +0x01400000 | 0x92a00000 +0x01400000 |

  The rest (hyp, xbl_aop, smem, removed_regions, camera/wlan/npu PIL, qseecom, cdsp_sec, cont_splash) is the same.
  Size-only pools are placed by the bootloader at boot: take the real map from the phone (`/proc/iomem`).
- **Partitions:** dynamic partitions (`super`), unlike guacamole.

## Decisions
- **Memory:** 8 GB for XNU + **3 GB GPU pool** (guacamole: 5 GB + ~2 GB). Pool first from ranges XNU cannot use,
  topped up from normal RAM. Exact ranges from the phone's live memory map.
- **Partition layout:** `super` untouched (room to grow for Android / One UI 4 later), then `userdata` (shrunk),
  then the **iOS root**, then the **macOS root** at the end. Firmware partitions (modem, persist, modemst, fsg, ...)
  untouched. Exact sectors only from the phone's real GPT, reviewed before anything is written.
- **Shim:** a hotdogg board entry next to guacamole (detected from the DT board-id/project), not a copy. Uses
  hotdogg's own DTB/DTBO from its stock images.
- **Kernel:** for now the shared tree `work/xnu-12377` of the ios-guacamole checkout; a hotdogg board config later.

## Bring-up order
1. Stock Android 12 checks on arrival: model HD1925, hardware, OEM unlocking state, then
   `adb shell 'getprop ro.boot.slot_suffix; getprop ro.boot.project_name; getprop ro.boot.hw_version;
   getprop ro.build.fingerprint; cat /proc/meminfo | head -2; ls -l /dev/block/by-name/'`.
2. **Full EDL backup of Android 12** (all partitions incl. bootloaders, firmware, super, boot, dtbo, persist,
   modemst1/2, fsg) before anything else. Local only, never in git (`backup/` is ignored): some hold the IMEI.
3. Android 12 has no bootloader unlock on this model: downgrade to Android 10 (MSM tool), unlock (patched method;
   removes `reserve.img`, so no delta OTAs afterwards). Do this on one phone first.
4. Optionally restore Android 12 firmware/vendor from the backup (for One UI 4) — only after confirming on hotdogg
   that Android 12's abl keeps an unlocked phone unlocked, and that there is no anti-rollback problem.
5. Recovery via `fastboot boot`: save boot, dtbo, firmware and `/proc/iomem`; read the GPT.
6. Repartition (plan above), then the first `fastboot boot` of our shim, then iOS, then macOS.

## Kernel and boot image prep (2026-11-25, before the phone is unlocked)
- **Kernel** (`xnu/ios27/xnu12377-board-adt.diff`, macos27 patch `0029-board-adt-gpu-pool-battery.patch`, already
  in the shared `work/xnu-12377`): the GPU pool ranges come from ADT `/sweet-gpu pool-ranges` and the battery
  design capacity from ADT `/sweet-board battery-design-mah`. Without them (every guacamole ADT) the kernel keeps
  guacamole's values: pool 2025 MiB in 5 ranges, 4000 mAh. Boot log lines: `SWEET GPU: pool ... from the ADT|the
  guacamole table`, `SWEET BATTERY: design capacity N mAh`.
- **`tools/mkadt.py --ram 6|8|12`** (GB of DDR on the phone; implies `--highmem`, replaces `--ram5g`): the 7 Pro
  ships with 6, 8 or 12 GB. XNU's window starts at 0x1_00000000; the GPU pool's high range runs from its top to the
  end of DDR (0x80000000 + RAM), plus the same four low ranges:
  6 GB: XNU 3.5 GiB, pool 1513 MiB. 8 GB: XNU 5 GiB, pool 2025 MiB (`--ram 8` = `--ram5g` exactly, no pool-ranges
  written). 12 GB: XNU 8 GiB, pool 3049 MiB. Only 8 GB has run on a phone; the others print a warning.
- **`tools/mkadt.py --hotdogg`** (implies `--guacamole --ram 12`): the 12 GB layout plus `/sweet-board` (hotdogg,
  4085 mAh). GPU firmware from `research/gpu/fw-hotdogg/`, haptic RAM from `dtb/hotdogg/aw8697_haptic.bin` (both
  from hotdogg's own /vendor/firmware, not in git). Any layout that writes pool-ranges refuses to build without the
  GPU firmware (without /sweet-gpu the kernel would use the 8 GB table). Guacamole ADTs from the old flags are
  unchanged (same dump for every flag set).
- **Shim `BOARD=hotdogg shim/build.sh`**: same menu as guacamole. Every menu build (guacamole too) now checks the
  tree ABL passes: `qcom,board-id` <8 0> + "18821" in the model (guacamole) or <8 2> + "19861" (hotdogg). On the
  wrong phone it shows why and powers off after 60 s, before anything is read or written. The loader also refuses
  a payload whose RAM window (plus the panic log) is not RAM in the phone's own `/memory` node ("this phone has
  less RAM than the payload was built for"), before copying anything; the menu then shows that reason. IMEM restart reason and
  PMIC-PON reboot are guacamole's values until hotdogg's live FDT is read.
- **`tools/mkmenuboot.py --board guacamole|hotdogg`** (default guacamole): refuses a shim or payload ADT for the
  other phone. The stock boot.img DTB is the generic SM8150 set on both phones (identity lives in dtbo), so it
  is not checked; use hotdogg's own stock boot.img anyway.

### To fill in from the phone (after unlock, from TWRP or Android with adb)
1. From TWRP (root; Android without root shows zeros): `adb shell cat /proc/iomem > backup/hotdogg-iomem.txt` (System RAM ranges: confirm 0x3_80000000 top and that
   0xa0000000-0xa4c00000, 0xace00000-0xbbb00000, 0xc4000000-0xf0000000, 0xfd800000.. are plain System RAM).
2. `adb pull /sys/firmware/fdt backup/hotdogg-live.dtb` (board-id, model, restart_reason in msm-imem).
3. `adb pull /vendor/firmware/a640_gmu.bin`, `a630_sqe.fw`, `a640_zap.mdt`, `a640_zap.b00..b02` into
   `research/gpu/fw-hotdogg/`; the AW8697 f0 and its `aw8697_haptic_<f0>.bin` into `dtb/hotdogg/aw8697_haptic.bin`.
4. Stock `boot.img` and `dtbo.img` from the MSM package (or the EDL backup).

## Unlock and backup (2026-11-28, done)
- **EDL:** a cable that carries data matters (the first one never showed the phone). Power off fully (fastboot menu
  "Power off"; a charging screen means it is not off), hold Vol Up + Vol Down, plug in: `QUSB_BULK` / 0x9008.
  `adb reboot edl` is ignored by stock OxygenOS. Loader: `prog_firehose_ddr.elf` (not `_lite`) from the MSM
  package's `hotdogg_13_O.01_211012.ops`, decrypted with bkerler's `oppo_decrypt` (`opscrypto.py decrypt`).
- **edl** (bkerler, 3.62) in its own venv on Homebrew Python 3.12 (macOS's Python 3.9 can't install it). Its
  `Library/Connection/seriallib.py` needed `termios: ModuleType | None = None` changed to `termios = None`.
- **Backup** (`backup/edl-a12`, git-ignored): every partition of LUNs 0-5 except userdata (`edl rl dumps
  --skip=userdata,super --genxml`, 2.9 GB, with rawprogram0-5.xml and each LUN's GPTs), `super.img` (14 GiB,
  `gDla` at 4096), `SHA256SUMS.txt` (134 files). Includes persist, modemst1/2, fsg, mdm1m9kefs1-3/c.
- **Unlock:** MSM (Android 10), then OEM unlocking + `fastboot flashing unlock`.
- **Back to Android 12, still unlocked:** the bootloader's fastboot refuses xbl/abl ("Flashing is not allowed for
  Critical Partitions"; `flashing unlock_critical` answers "already unlocked"), so the slot-a firmware went in
  from fastbootd (`fastboot reboot fastboot`): xbl, xbl_config, abl, aop, bluetooth, boot, cmnlib, cmnlib64,
  devcfg, dsp, dtbo, hyp, imagefv, keymaster, LOGO, mdtp, mdtpsecapp, modem, multiimgoem, qupfw, storsec, tz,
  uefisecapp, vbmeta, recovery, vbmeta_system from the backup; then super from the bootloader, `fastboot -w`.
  Never written: devinfo (keeps the unlock), persist, modemst1/2, fsg, mdm EFS, frp, keystore, param, oem_*,
  secdata, ddr/cdt, fw_ufs*, slot b (still the MSM Android 10 set).
- Result: Android 12 on slot a, `ro.boot.verifiedbootstate` orange, `ro.boot.flash.locked` 0, fastboot
  `unlocked: yes`, IMEI present. Android 12's abl shows no unlocked-bootloader warning screen in this state.

## Live data (2026-11-28, Magisk root on stock Android 12; files in backup/, not in git)
- Board: model "SDX55M MTP 19861 53 54", board-id <8 2>, msm-id <0x169 0x20000>, hw_version 53 (PVT). MemTotal
  11.3 GiB. System and vendor fingerprints match (super's leftover `*_a-cow` snapshot partitions are harmless).
- Live `/memory`: 0x80000000-0xb9900000, 0xc0000000-0x3_80000000. The first bank ends at **0xb9900000**
  (guacamole 0xbbb00000), so `mkadt.py --hotdogg` stops the third low GPU-pool range there (0xace00000-0xb9900000,
  203 MiB); the other low ranges and the high range 0x3_00000000-0x3_80000000 are System RAM. XNU window
  0x1_00000000-0x3_00000000 is System RAM.
- Static reserved-memory as in the table above (modem 0x8dc00000 +50 MiB, etc.); qseecom 0x9e400000,
  cdsp_sec 0xa4c00000 +60 MiB, mtp_mem 0xac300000 +11 MiB: same places as on guacamole.
- IMEM restart reason 0x146bf65c and PON at SID0 0x800: the same as guacamole (shim/board.h needs no change).
- AW8697: f0 169.7 Hz (cali 169.2): `dtb/hotdogg/aw8697_haptic.bin` = vendor `aw8697_haptic_170.bin` (all of
  hotdogg's RAM tables differ from guacamole's; the full set is in `dtb/hotdogg/haptic-ram/`).
- GPU firmware from vendor_a in the super backup: SQE and GMU identical to guacamole's, **zap differs**
  (`a640_zap.mdt`, `.b01`): hotdogg needs its own (`research/gpu/fw-hotdogg/`).

## Partition layout (2026-11-28, written)
LUN0, 4 KiB sectors (`tools/gpt-split-userdata.py`, from the raw LBA 0-5 / 61409275-61409279 read over EDL):

| Partition | Sectors | Size |
| --- | --- | --- |
| `userdata` (entry 21) | 3934120-19456767 | 59.21 GiB (was 219.25; start, type and GUIDs kept) |
| `ios27` (entry 22) | 19456768-40432383 | 80.02 GiB (80 GiB root + 16 MiB; `ufsroot=ios27`) |
| `macos` (entry 23) | 40432384-61408250 | 80.02 GiB |
| (no entry) | 61408251-61409274 | 4 MiB, the boot menu's block (last usable LBA - 1023) |

- Written with `edl ws` (head at LBA 0, tail at 61409275) and read back with `cmp`; old tables in
  `backup/edl-a12/gpt-lun0/lun0-{head,tail}.bin`. The OnePlus loader takes writes only with edl's OnePlus token
  (`pk`/`token` on `<program>`, which edl adds itself); a first `ws` came back without writing.
- **hotdogg's Android 12 ABL fastboot works with 119 partitions** (guacamole's hangs at 119): `getvar
  partition-size` answers for all three, then `fastboot -w` formatted the smaller userdata.

## First boots (2026-11-28)
- **Shim:** `fastboot boot` of a BOARD=hotdogg menu image shows the menu; display, keys and touch work.
  - hotdogg's Android 12 ABL leaves the UFS logical units stopped (sense 2/04/02 "initializing command
    required" on every LUN): `shim/ufs.c` `ufs_wake` sends START STOP UNIT (Active) to the UFS Device W-LUN
    (0xd0) when LUN 0 says so. `ufs_find_diag` / `ufs_last_sense` show why a partition search failed.
  - hotdogg's ABL puts its DTB (0x854fd000) in the top 2 MiB block under hyp: `shim/android.c` then builds
    Android's ramdisk/DTB/trampoline under ABL's DTB instead.
  - The Android entry still ends in QUALCOMM CrashDump after the jump into OxygenOS 12's kernel (layout checked
    on screen with `ANDROID_DEBUG=1 shim/build.sh`; the RAM dump's log area was damaged by the reset). Parked:
    Android will be a self-built ROM (One UI) later.
- **iOS 27 boots to the Setup Assistant** ("Hello"), from `tools/hotdogg-mkboot.sh` (FROM= guacamole's
  gpuirq2 image through `tools/payload-reboard.py`, `mkadt.py --hotdogg --identity d73 --scale2`), with
  `research/ios27.2/ios27-root-80g-fixed.simg` flashed to `ios27` (`fastboot flash -S 512M ios27 ...`).
  With `CONSOLE=1` (`-v`) the screen went from the shim's iOS picture to the small Apple logo, without text.

## Wi-Fi (2026-11-28, open)
- wland on hotdogg (userland/wland, board from the ADT's /sweet-board): modem region 0x8dc00000 + 0x3200000 (its
  modem.mdt loads 0x8dc00000-0x90c00000, 5 MB of segments; guacamole's is 76 MB), cx.lvl vote only (its DT
  proxy-votes vdd_cx only; an mss.lvl vote never completes), no HOST_CAP; firmware and EFS from hotdogg's own modem_a
  and LUN5 (tools/hotdogg-wifi-box.sh, SWEETBOX). wland's output reaches the kernel ring with sweetnull=...,wland.
- Reached: modem up in 100 ms, GLINK/QRTR/rmtfs/pd-mapper/tftp, wlanmdsp.mbn served, WLFW, MSA READY. Then CAP
  answers QMI error 119 = QMI_ERR_PLAT_CCPM_CLK_INIT_FAILED (hotdogg's icnss: "RF card not present"). Same icnss/BT
  nodes, rails and voltages as guacamole; HOST_CAP and the mss vote ruled out.
- On Android the SDX55 (esoc0, PCIe RC1 + MHI, sdx55m/sbl1.mbn) is up at 11 s, WLAN FW ready at 19.9 s.
  Stopping vendor.mdm_helper or vendor.per_proxy does not take esoc0 offline (pm-service holds subsys_esoc0).
- `wland mdm` / `up` on hotdogg (userland/wland/mdm.c): esoc's power-on (PM8150L GPIO9 soft-reset pulse, TLMM135
  ap2mdm-status high, 141 errfatal low): works (GPIO9 was held low since boot), mdm2ap-status stays 0 without
  PCIe, CAP still 119. Next: the full SDX55 bring-up (PCIe RC1, MHI, SBL over BHI, then its images), needed for
  cellular anyway.

## SDX55 PCIe1 bring-up (2026-11-28, not yet device-tested)
- Updated `xnu/ios27/xnu12377-sdx55-pcie.diff` and `bsd/dev/sweet_pcie1.c` in the shared XNU tree. The probe is
  inert unless `/sweet-board` is present in the ADT; `sweetpcie1=0` opts out, so guacamole is unaffected. TLMM
  now maps North at 0x03900000 for GPIOs 102-104 and South at 0x03d00000 for 53/135/141/142. Before any TLMM
  write, it checks every used pin on its selected tile; a CFG=0 and IO=0 result logs `wrong tile?` and aborts
  the bring-up without writes. PERST
  is active-low: it is held low while RC1 rails/GDSC/clocks/resets and the DT PHY sequence are set up, and is
  released high only after modem power-on. The driver reuses the serialized kernel SPMI helper for PM8150L
  GPIO9 (SID 4, peripheral 0xc8); the helper's allowlist is extended only for GPIO9. GPIO9 pulses low for
  150 ms, then releases; TLMM GPIO135 is raised after another 150 ms. GPIO142/53 status is logged while waiting
  up to 2 s for mdm2ap-status (continues on timeout), then PCIe trains and logs endpoint identity/BARs/link.
  PM8150L GPIO9 register addresses are formed from peripheral base 0xc800 plus register offsets 0x40-0x46;
  failed writes log the exact register and value.
  RC sequencing references: OnePlus SM8150 `drivers/pci/host/pci-msm.c` and SM8150 GCC clock/reset definitions.
- Build: iOS `DEVELOPMENT_ARM64_SWEET`, `obj-ios26-sweet`; kernel at
  `work/ios-sweet-latest/work/xnu-12377/BUILD/obj-ios26-sweet/DEVELOPMENT_ARM64_SWEET/mach.development.sweet`,
  20,523,912 bytes, SHA-256 `26f741647e93a2decf72feb289196bfbdda668532ed23605e3059bab6c577a57`. It contains 64
  `SWEET PCIE1` strings. The userland `mdmload` tool is 50,320 bytes, SHA-256
  `264f9808f45d80248afee29ccdd46a26c9b6d1c2f7efa15c51d469170650bb20`.
- Stage 2a code now sizes/assigns BAR0 inside the live-DT RC1 memory window, sets bus 0->1->1 and its bridge window,
  programs outbound iATU region 1, and logs MHI registers including EE and state. The root-only `/dev/sweetmhi`
  takes `sbl1.mbn` for BHI; `userland/out/mdmload` is the sender. The local box script includes only the SBL image.
- **DMA transfer is fail-closed:** the live DT maps RC1 requester IDs through apps-SMMU streams 0x1e00-0x1e0f.
  DT does not reveal whether the ABL left those streams bypassed, translated or faulting. No SMMU registers are read
  or written by this build; BHI transfer returns EPERM unless `sweetpcie1dma=1` is explicitly set after verifying
  bypass. Do not enable it before that check. A transfer has not been run, so no SBL EE transition is confirmed.
- Stage 2b Sahara/MHI support is implemented locally but has not been device-tested. The driver sets up a control
  event ring plus a Sahara event ring and channels 2/3 in the reserved low pool, exposes root-only
  `/dev/sweetmhi_sahara` read/write, and logs MHI state, EE, ring completions and transfer completions. The userland
  server handles only HELLO, READ_DATA/READ_DATA_64, END_OF_IMAGE_TX and DONE; unknown messages stop the transfer.
  Firmware reads are read-only; EFS and mdmddr are only served, never modified. The code waits up to 30 seconds
  after DONE for AMSS/mission EE and mdm2ap-status high, then lets wland continue. No phone write or Stage 2b test
  was performed. Firmware and dumps remain local and are not in the patch.
- **Low DMA pool:** hotdogg XNU manages RAM starting at 0x1_00000000, while Linux's SDX55 MHI profile declares
  `dma_data_width = 32`. Reserve 0xc0000000-0xc4000000 (64 MiB of live `/memory` System RAM outside XNU's window)
  for MHI: 0xc0000000-0xc0200000 is the persistent, uncached BHI/SBL mapping; 0xc0200000-0xc4000000 is held for
  stage-2b MHI rings and Sahara buffers. The hotdogg GPU pool starts at 0xc4000000, so this range must stay out of
  future GPU pool changes. The only other fixed pools found are wland at 0xe0000000, GPU zap metadata at
  0xf0000000, and adspd FastRPC at 0xfd800000-0xfe9xxxxx; none overlap the MHI range.
- Rebuilt `mach.development.sweet` from the shared XNU tree with the fixed low MHI pool. It maps the first 2 MiB
  uncached at 0xc0000000, copies userspace input through a temporary kernel bounce buffer, writes BHI address-high
  as 0 and address-low as 0xc0000000, retains the mapping for kernel lifetime, and preserves the contents through
  the PBL-to-SBL transition.
  Build succeeded; `sweet_pcie1.c` has only generated reserved-identifier warnings. Kernel SHA-256
  `3c17d88faa754b56035b1d79816c11014b553e372b70def9ff96a2fee3de749a`; log:
  `xnu12377-hotdogg-mhi-lowpool-build.log`. No firmware transfer or phone write was run.
- Follow-up: `PCIE1_MHI_GLOBAL` is now zero so host-side MHI offsets are read from BAR0 directly. Before checking
  BHIOFF, the driver logs BAR0 offsets 0x00-0x4c (20 words) in two lines; the existing BHI bounds check remains
  against BAR0's 4 KiB size. Updated `xnu/ios27/xnu12377-sdx55-pcie.diff` from the current driver source and rebuilt
  `mach.development.sweet` successfully (20,524,016 bytes, SHA-256
  `ce714954bd16102d4e94d408fdab940eeb38e9cae448d21e53640985e8f00a14`). Log:
  `xnu12377-hotdogg-mhi-offset-build.log`. No device test or phone write was run.
- Compile-only fixes in `sweet_pcie1.c`: include `<sys/uio_internal.h>` for the full `struct uio` definition and use
  `uio_resid_64`. The only warnings from this driver are four reserved-identifier warnings generated by XNU's
  lock-startup macros. Build log: `xnu12377-hotdogg-mhi-stage2a-build.log`. No phone access or firmware transfer was
  performed.


## SDX55 Stage 2b local build (2026-11-28, not device-tested)
- `bsd/dev/sweet_pcie1.c` now reserves the Stage 2b region starting at 0xc0200000 (62 MiB of the already excluded
  0xc0000000-0xc4000000 low pool), maps it uncached, and holds MHI channel/event/command contexts, rings, and transfer
  buffers there. Channels 2/3 are used for Sahara UL/DL; `/dev/sweetmhi_sahara` is root-only and available only on
  hotdogg when `sweetpcie1dma=1`. The MHI status ioctl refreshes events so the userland DONE wait can observe EE/state.
  Userland `mdm.c` serves the SDX55 image table and the read-only EFS/mdmddr backups; qdsp6sw can be one file or
  concatenated `.0` + `.1`, read as one image by offset. After DONE, it waits at most 30 seconds for AMSS and
  mdm2ap-status high before continuing WLAN startup. This is untested on hardware; MHI channel/context details and
  Sahara packet behavior still need a device run.
- The requested 48 MiB qdsp chunk made part 1 exceed SWEETBOX's 64 MiB maximum (82,363,392 bytes). With approval,
  `tools/hotdogg-wifi-box.sh` now splits qdsp at 32 MiB: `outputs/hotdogg-sdx55-stage2b-part1.img` contains base
  files plus a 32 MiB `.0` (65,586,176 bytes, SHA-256 `f2c2b051c2fd71eca92aa40a0e272efa567f1b71bdc58a5c344294a0b847853d`), and
  `...part2.img` contains the remaining `.1` (50,536,960 bytes, SHA-256 `a837abfc26d851c77ebd305983fd07b056fe643e8461ed9ef0d1a81daa310129`). Both are below 64 MiB; the packer still refuses
  boxes over the limit. Both are local outputs; modem firmware/EFS remain out of git.
- iOS `DEVELOPMENT_ARM64_SWEET` kernel was built from the shared XNU tree at
  `work/ios-sweet-latest/work/xnu-12377/BUILD/obj-ios26-sweet/DEVELOPMENT_ARM64_SWEET/mach.development.sweet`
  (20,526,008 bytes, SHA-256 `95925fc33c0772f4a900cbb3110b77a550c631f179d212ffd16731c20cb0c1f3`). Build log:
  `xnu12377-hotdogg-mhi-stage2b-build.log`. The cdev status output uses `bcopy` rather than an unaligned typed
  pointer store. The remaining `sweet_pcie1.c` warnings are XNU reserved-identifier warnings emitted by its allocation
  macros; no compile errors.
- `userland/out/wland` was rebuilt and ad-hoc signed (248,096 bytes, SHA-256 `66432a773b31092a1a8379dc936f791a357ffacf35d09272bdb1418c641ecfb8`).
  Existing unrelated warnings remain in `wland.c` (two missing-field initializers) and `radio.c` (operator
  parentheses). No build or device interaction was performed on the phone.

## PCIe1 / SDX55 parked (2026-11-28)
- Off by default: `tools/hotdogg-mkboot.sh` adds `sweetpcie1=0`; `PCIE1=1` builds with `sweetpcie1dma=1` instead.
  wland's boot job no longer powers or loads the SDX55 (`wland mdm`, `wland mdm-sbl` remain for manual tests).
- Where it got to: link up (17cb:0306, Gen3 x2), BAR0/MHI registers read, apps-SMMU SIDs 0x1e00 and 0x1e01 through
  translation-off banks (exact SMRs only; masked ones read back 0), SBL over BHI from the 0xc0000000 pool reached
  EE=1 once (kernel ce714954). Later BHI loads fail with code 0xef120700 (image read back intact, not explained), and
  from a full power-off the PCIe1 path resets the phone (with sweetpcie1=0 it boots).
- Wi-Fi does not depend on it: CAP error 119 is icnss's "RF card not present" (the WCN3990), per hotdogg's Android
  kernel strings; the WLAN DT (supplies, voltages, BT node, RF clock users) is identical to guacamole's.

## Wi-Fi parked (2026-11-28)
- CAP still answers 119 (icnss: "RF card not present"). Ruled out on device: the WCN3990 supplies and clock are
  really on (`wland vregs`, read-only, runs in the boot job: L1a 752 mV, L7a 1800 mV, L2c 1304 mV, L11c 3104 mV
  all status 0x87, RF_CLK2 on); turning RF_CLK1 on as well changes nothing (tested, vote removed again). wland's QMI
  order matches hotdogg's Android icnss (ind register, MSA info, MSA ready, CAP).
- hotdogg's wlanmdsp is WLAN.HL.3.2.0-00407 (guacamole: 3.2.0.c2-00011). Its strings place the failure in CCPM
  clock init talking to the RF chip ("ccpm_rf_xo_enable: error in reading xo_type", "ccpm_rfactrl_wsi_test failed").
- On Android, hotdogg's kernel calls itself an APQ platform and pm-service loads the SoC modem (13.0 s) only after
  the SDX55 is up (11 s). Next real step, if resumed: trace Android (icnss/QMI and the MPSS's own logs) instead of
  guessing from iOS.
- Tried guacamole's wlanmdsp (WLAN.HL.3.2.0.c2-00011, same Qualcomm signing chain) on hotdogg: the MPSS loads it,
  CAP still answers 119. So not the WLAN firmware build: hotdogg's MPSS (APQ-platform build) or board state that
  Android sets up. Boxes: shim/out/hotdogg-wlanfw-guac.img / hotdogg-wlanfw-own.img (git-ignored).

## Wi-Fi needs the SDX55 (2026-11-29, proven)
- Android 12 (Magisk boot) with dtbo_a's `qcom,mdm3` compatible changed (`backup/dtbo_a-nosdx55.img`, so esoc never
  powers the SDX55): icnss logs `QMI Server Connected`, then `icnss_qmi: RF card not present`, cnss-daemon
  `RF card Not Present`: the same CAP error 119 as under iOS. Wi-Fi on hotdogg depends on the SDX55 running.
- So the PCIe1 / SDX55 bring-up is back on: wland's boot job powers and loads it again; boot images need `PCIE1=1`
  (`tools/hotdogg-mkboot.sh`). Open: the cold-boot reset in the PCIe1 path, BHI code 0xef120700 after the first
  SBL load, then Sahara to mission mode.

## Wi-Fi radio up on hotdogg (2026-11-29)
- Kernel c3f917e6 (on-demand SDX55 power/link/BHI, cacheable pool + PoC clean, RC windows/BARs disabled,
  BDF-to-SID table programmed as Linux 1_9_0; RC1 iommu-map in the ADT via mkadt --hotdogg) + wland sending the
  full sbl1.mbn (548056 B; its hash segment sits at 0x84000, so no 512 KiB cut): BHI success, EE=1 (SBL).
- With the SDX55 in SBL, WLFW CAP passes (chip 0x30224), FW READY, WMI READY, passive scans hear ~30 networks and
  hand them to wifid. Boot image: `PCIE1=1 tools/hotdogg-mkboot.sh` (+ `sweetpcie1sync=1` while debugging).
- Open: right after SBL the link drops (MHI regs read 0xffffffff), so Sahara never runs (cellular needs it); the
  WLAN firmware on the phone is still guacamole's wlanmdsp from the A/B test (works; hotdogg-wlanfw-own.img restores).

## Wi-Fi working on hotdogg (2026-11-29)
- Joins from Settings and gets a DHCP lease in bridge mode (`PCIE1=1 tools/hotdogg-mkboot.sh`, sweetwifid=1).
- Last two fixes: wland loads hotdogg's own board file `2bdwlan.t0a` (Android's persist/bdwlan.bin, md5 in
  ro.vendor.oplus.wifi.bdfver; added to tools/hotdogg-wifi-box.sh), and the root's
  /var/preferences/SystemConfiguration/preferences.plist had no NetworkServices/Sets/CurrentSet, so configd never
  ran DHCP on en0. Installed a default set "Automatic" with one "Wi-Fi" service on en0 (IPv4 DHCP, IPv6
  Automatic); the old file is kept as preferences.plist.pre-wifisvc. A fresh hotdogg root needs the same.
- Debug fallback: `WIFID=0` boot image (no /dev/wlan): wland's own DHCP on a utun (ipnet.c), SSH works, Settings
  doesn't show the link.
