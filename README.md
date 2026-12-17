# fingerprint-06cb009a

Getting the **Synaptics 06cb:009a "Prometheus/Metallica" (VCSFW)** fingerprint
reader fully working on Linux — enroll, verify, **seamless no-click lock-screen
unlock**, and **fingerprint-only login after logout** — on a ThinkPad X1 Carbon
6th gen (Parrot/Debian, KDE Plasma 6, no display manager).

This sensor is **not supported by stock libfprint**. It works via the native
validity driver from libfprint **MR !626** (fork
[`ggiesen/libfprint`](https://gitlab.freedesktop.org/ggiesen/libfprint),
branch `wip/validity-vcsfw-driver`).

> This repo holds the **config files and glue** I wrote, plus a complete guide.
> It does **not** vendor the patched `libfprint` build or the Lenovo firmware
> (third-party / licensing) — build/extract those per the steps below.

## What's here

| Path | What |
|---|---|
| `pam/kde-fingerprint`, `pam/kde-smartcard`, `pam/kde` | the three KDE lock-screen PAM services (the key fix). |
| `lockscreen/NoPasswordUnlock.qml` | patched Plasma lock-screen QML (auto-unlock, no "Unlock" button). |
| `systemd/getty-autologin.conf` | getty autologin drop-in (replaces the display manager). |
| `shell/bash_profile` | launches Plasma on tty1 + locks on logout→re-login. |
| `gui/fingerprint-enroll.py` | GTK3 enroll/verify/delete front-end (D-Bus to fprintd). |
| `desktop/` | menu entry + icon for the GUI. |

Install the GUI by copying `gui/fingerprint-enroll.py` and `desktop/fingerprint-enroll.svg`
to `/usr/local/share/fingerprint-enroll/` (the paths the `.desktop` references), then
`desktop/fingerprint-enroll.desktop` to `~/.local/share/applications/` — or edit the
`Exec=`/`Icon=` paths in the `.desktop` to wherever you put them.

## Build & install the driver (summary)

1. **Build patched libfprint** (meson) from the `ggiesen` fork above → produces
   `libfprint-2.so.2.0.0` (1.94.100). Back up the stock `.so` **outside** its
   directory, then install the build's `.so` over
   `/usr/lib/x86_64-linux-gnu/libfprint-2.so.2.0.0` and `ldconfig`.
   **`sudo apt-mark hold libfprint-2-2`** so an apt upgrade doesn't overwrite it.
2. **Data + firmware**: install the `ppa:m-jedrasik/libfprint-validity` data/firmware
   debs into `/usr/share/libfprint/validity/` (incl. `06cb_009a/*.bin`). Extract the
   Lenovo sensor firmware (`6_07f_lenovo_mis_qm.xpfwext`) with
   `validity-firmware --installer <lenovo.exe> --destination /usr/share/libfprint/validity`.
   Note: the tool's default dest `/var/lib/libfprint/validity` is **not** a driver
   search path — it must be `/usr/share/libfprint/validity`.
3. Keep stock `fprintd` + `libpam-fprintd` (we only swapped libfprint).
4. `sudo pam-auth-update` → enable fingerprint; enroll **once** through fprintd.

## Key gotchas (full detail in `docs/`)

- **soname symlink**: `libfprint-2.so.2` must point at *our* build, not a `.stock`
  file in the same dir, or fprintd silently falls back to stock and reports
  "No driver found for 06CB:009A".
- **on-chip storage**: templates live on the chip. Enrolling the same finger twice
  (standalone example *and* fprintd) breaks verify. Wipe with the build's
  `examples/clear-storage`, `fprintd-delete $USER`, re-enroll once.

## Lock screen (seamless unlock) — the real fix

KDE's `kscreenlocker` runs three parallel PAM services: `kde` (password),
`kde-fingerprint` + `kde-smartcard` (non-interactive). All three were **missing**
on Parrot → they fell back to `/etc/pam.d/other`→`common-auth`, whose `pam_unix`
emits a "Password:" prompt the non-interactive fingerprint worker can't answer,
so it **hangs** and a successful match never unlocks. Fix = the three files in
`pam/`:
- `kde-fingerprint`: `auth required pam_fprintd.so` only.
- `kde-smartcard`: `auth required pam_deny.so` (no smartcard; stops it stalling).
- `kde`: password only (no fprintd), so only `kde-fingerprint` claims the reader.

Plus the patched `lockscreen/NoPasswordUnlock.qml` (`Qt.callLater(Qt.quit)` in
`Component.onCompleted`) so it auto-unlocks instead of showing an "Unlock" button.
Diagnose safely with `kscreenlocker_greet --testing`.

## Login after logout (no display manager)

LightDM/slick-greeter can't auto-submit on fingerprint and won't re-autologin after
logout; SDDM has zero fingerprint support. Solution = drop the DM, autologin via
getty (re-fires on every logout):
- `systemd/getty-autologin.conf` → `/etc/systemd/system/getty@tty1.service.d/autologin.conf`
  (replace `YOUR_USERNAME` in it with your login name first)
- `sudo systemctl set-default multi-user.target && sudo systemctl disable lightdm`
- `shell/bash_profile`: on **tty1 only**, `exec startplasma-wayland`; on a
  logout→re-login it locks the session (a `/dev/shm` marker distinguishes the
  first login of a boot from a re-login).

Net: boot → straight in; logout → auto re-login → lock screen → fingerprint. No
greeter, click, or password anywhere.

## Revert

`sudo cp <stock-backup> /usr/lib/x86_64-linux-gnu/libfprint-2.so.2.0.0 && sudo ldconfig`
(or `sudo apt install --reinstall libfprint-2-2`), untick fingerprint in
`pam-auth-update`, remove the getty drop-in and restore a display manager.

MIT licensed (the files in this repo). Driver/firmware are third-party.
