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
