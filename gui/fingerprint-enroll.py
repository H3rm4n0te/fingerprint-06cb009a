#!/usr/bin/env python3
"""
Fingerprint Enrollment — a small GTK front-end for fprintd.

Talks to the fprintd system service over D-Bus (net.reactivated.Fprint) to
enroll, verify, and delete fingerprints for the current user. Pairs with the
patched libfprint validity driver (06cb:009a). Run as your normal user:

    python3 fingerprint-enroll.py

No root needed — fprintd + polkit handle authorization.
"""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk, Pango

import dbus
from dbus.mainloop.glib import DBusGMainLoop

FPRINT = "net.reactivated.Fprint"
MANAGER_PATH = "/net/reactivated/Fprint/Manager"
MANAGER_IFACE = "net.reactivated.Fprint.Manager"
DEVICE_IFACE = "net.reactivated.Fprint.Device"
PROPS_IFACE = "org.freedesktop.DBus.Properties"

FINGERS = [
    ("left-thumb", "Left thumb"),
    ("left-index-finger", "Left index"),
    ("left-middle-finger", "Left middle"),
    ("left-ring-finger", "Left ring"),
    ("left-little-finger", "Left little"),
    ("right-thumb", "Right thumb"),
    ("right-index-finger", "Right index"),
    ("right-middle-finger", "Right middle"),
    ("right-ring-finger", "Right ring"),
    ("right-little-finger", "Right little"),
]
LABELS = dict(FINGERS)

ENROLL_MSG = {
    "enroll-stage-passed": ("Good — keep going", "ok"),
    "enroll-retry-scan": ("Didn't catch that — touch again", "warn"),
    "enroll-swipe-too-short": ("Swipe a little longer", "warn"),
    "enroll-finger-not-centered": ("Center your finger on the reader", "warn"),
    "enroll-remove-and-retry": ("Lift your finger, then touch again", "warn"),
    "enroll-data-full": ("Sensor storage is full", "err"),
    "enroll-duplicate": ("That finger is already enrolled", "err"),
    "enroll-failed": ("Enrollment failed — start over", "err"),
    "enroll-completed": ("Enrollment complete!", "ok"),
}
VERIFY_MSG = {
    "verify-match": ("✓  Match — it's you", "ok"),
    "verify-no-match": ("✗  No match", "err"),
    "verify-retry-scan": ("Touch again", "warn"),
    "verify-swipe-too-short": ("Swipe a little longer", "warn"),
    "verify-finger-not-centered": ("Center your finger", "warn"),
    "verify-remove-and-retry": ("Lift your finger, then touch again", "warn"),
    "verify-disconnected": ("Reader disconnected", "err"),
    "verify-unknown-error": ("Reader error", "err"),
}

CSS = b"""
window { background: #0d1117; }
label { color: #e6edf3; }
.title { font-size: 20px; font-weight: 800; }
.sub { color: #8b949e; font-size: 12px; }
.device { color: #58a6ff; font-weight: 600; }
.status { font-size: 16px; font-weight: 700; }
.ok   { color: #3fb950; }
.warn { color: #d29922; }
.err  { color: #f85149; }
.muted{ color: #8b949e; }
list, row { background: #161b22; }
row { padding: 6px 10px; border-bottom: 1px solid #21262d; }
row:selected { background: #1f6feb; }
.badge { color: #3fb950; font-weight: 700; }
button { background: #21262d; color: #e6edf3; border: 1px solid #30363d;
         border-radius: 8px; padding: 8px 14px; }
button:disabled { opacity: 0.45; }
.primary { background: #238636; border: none; color: #ffffff; font-weight: 700; }
.danger { color: #f85149; }
progressbar progress { background: #238636; }
progressbar trough { background: #161b22; min-height: 10px; }
"""


class FingerprintApp(Gtk.Window):
    def __init__(self):
        super().__init__(title="Fingerprint Enrollment")
        self.set_default_size(720, 460)
        self.set_border_width(0)

        self.bus = dbus.SystemBus()
        self.dev = None
        self.dev_obj = None
        self.stages = 8
        self.claimed = False
        self.busy = False
        self.cur_stage = 0

        self._apply_css()
        self._build_ui()
        self._connect_device()
        self.refresh_enrolled()

    # ---------------------------------------------------------------- styling
    def _apply_css(self):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _css(self, widget, *classes):
        ctx = widget.get_style_context()
        for c in classes:
            ctx.add_class(c)
        return widget

    # ------------------------------------------------------------------- ui
    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # header
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head.set_border_width(18)
        t = self._css(Gtk.Label(label="Fingerprint Enrollment", xalign=0), "title")
        head.pack_start(t, False, False, 0)
        self.dev_label = self._css(Gtk.Label(label="Looking for a reader…", xalign=0), "device")
        head.pack_start(self.dev_label, False, False, 0)
        root.pack_start(head, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        body.set_border_width(18)
        body.set_property("margin-top", 0)
        root.pack_start(body, True, True, 0)

        # left: finger list
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.set_size_request(260, -1)
        self._css(Gtk.Label(label="CHOOSE A FINGER", xalign=0), "sub")
        lbl = self._css(Gtk.Label(label="CHOOSE A FINGER", xalign=0), "sub")
        left.pack_start(lbl, False, False, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-selected", self.on_select)
        self.rows = {}
        for fid, name in FINGERS:
            row = Gtk.ListBoxRow()
            rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            nm = Gtk.Label(label=name, xalign=0)
            badge = self._css(Gtk.Label(label="", xalign=1), "badge")
            rb.pack_start(nm, True, True, 0)
            rb.pack_end(badge, False, False, 0)
            row.add(rb)
            row.fid = fid
            row.badge = badge
            self.rows[fid] = row
            self.listbox.add(row)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add(self.listbox)
        left.pack_start(sc, True, True, 0)
        body.pack_start(left, False, False, 0)

        # right: action + progress
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        self.status = self._css(
            Gtk.Label(label="Pick a finger, then Enroll.", xalign=0), "status"
        )
        self.status.set_line_wrap(True)
        right.pack_start(self.status, False, False, 0)

        self.hint = self._css(
            Gtk.Label(label="The reader is the small pad on your laptop.", xalign=0), "muted"
        )
        self.hint.set_line_wrap(True)
        right.pack_start(self.hint, False, False, 0)

        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_text("")
        right.pack_start(self.progress, False, False, 0)

        # buttons
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_enroll = self._css(Gtk.Button(label="Enroll"), "primary")
        self.btn_enroll.connect("clicked", self.on_enroll)
        self.btn_verify = Gtk.Button(label="Verify")
        self.btn_verify.connect("clicked", self.on_verify)
        self.btn_cancel = Gtk.Button(label="Cancel")
        self.btn_cancel.connect("clicked", self.on_cancel)
        self.btn_cancel.set_sensitive(False)
        btns.pack_start(self.btn_enroll, False, False, 0)
        btns.pack_start(self.btn_verify, False, False, 0)
        btns.pack_start(self.btn_cancel, False, False, 0)
        right.pack_start(btns, False, False, 0)

        btns2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_del = self._css(Gtk.Button(label="Delete this finger"), "danger")
        self.btn_del.connect("clicked", self.on_delete)
        self.btn_delall = self._css(Gtk.Button(label="Delete all"), "danger")
        self.btn_delall.connect("clicked", self.on_delete_all)
        btns2.pack_start(self.btn_del, False, False, 0)
        btns2.pack_start(self.btn_delall, False, False, 0)
        right.pack_start(btns2, False, False, 0)

        spacer = Gtk.Box()
        right.pack_start(spacer, True, True, 0)
        self.foot = self._css(Gtk.Label(label="", xalign=0), "sub")
        right.pack_start(self.foot, False, False, 0)

        body.pack_start(right, True, True, 0)

    # --------------------------------------------------------------- device
    def _connect_device(self):
        try:
            mgr = dbus.Interface(
                self.bus.get_object(FPRINT, MANAGER_PATH), MANAGER_IFACE
            )
            path = mgr.GetDefaultDevice()
            self.dev_obj = self.bus.get_object(FPRINT, path)
            self.dev = dbus.Interface(self.dev_obj, DEVICE_IFACE)
            props = dbus.Interface(self.dev_obj, PROPS_IFACE)
            name = str(props.Get(DEVICE_IFACE, "name"))
            try:
                self.stages = int(props.Get(DEVICE_IFACE, "num-enroll-stages"))
            except Exception:
                self.stages = 8
            self.dev_label.set_text(f"● {name}")
            self.foot.set_text(f"{self.stages} scans per finger · device: {path}")
            self.dev_obj.connect_to_signal(
                "EnrollStatus", self.on_enroll_status, dbus_interface=DEVICE_IFACE
            )
            self.dev_obj.connect_to_signal(
                "VerifyStatus", self.on_verify_status, dbus_interface=DEVICE_IFACE
            )
        except dbus.DBusException as e:
            self.dev = None
            self.dev_label.set_text("● No fingerprint reader found")
            self._set_status(
                "fprintd reports no device. Is the service running?", "err"
            )
            self.foot.set_text(str(e.get_dbus_name()))

    def _claim(self):
        if self.claimed:
            return True
        try:
            self.dev.Claim("")
            self.claimed = True
            return True
        except dbus.DBusException as e:
            self._set_status("Could not access the reader (authorization denied).", "err")
            self.foot.set_text(str(e.get_dbus_message()))
            return False

    def _release(self):
        if not self.claimed:
            return
        try:
            self.dev.Release()
        except dbus.DBusException:
            pass
        self.claimed = False

    # ---------------------------------------------------------------- state
    def _set_status(self, text, kind="muted"):
        self.status.set_text(text)
        ctx = self.status.get_style_context()
        for c in ("ok", "warn", "err", "muted"):
            ctx.remove_class(c)
        ctx.add_class(kind)

    def selected_finger(self):
        row = self.listbox.get_selected_row()
        return row.fid if row else None

    def _set_busy(self, busy):
        self.busy = busy
        self.btn_enroll.set_sensitive(not busy)
        self.btn_verify.set_sensitive(not busy)
        self.btn_del.set_sensitive(not busy)
        self.btn_delall.set_sensitive(not busy)
        self.btn_cancel.set_sensitive(busy)
        self.listbox.set_sensitive(not busy)

    def on_select(self, _box, row):
        if row and not self.busy:
            self._set_status(f"{LABELS[row.fid]} selected.", "muted")

    # --------------------------------------------------------------- enroll
    def on_enroll(self, _btn):
        fid = self.selected_finger()
        if not self.dev or not fid:
            self._set_status("Pick a finger first.", "warn")
            return
        if not self._claim():
            return
        self.cur_stage = 0
        self.progress.set_fraction(0.0)
        self.progress.set_text(f"0 / {self.stages}")
        self._set_busy(True)
        self._set_status(f"Enrolling {LABELS[fid]} — touch the reader.", "warn")
        self.hint.set_text("Lift and touch repeatedly, covering different parts of your fingertip.")
        try:
            self.dev.EnrollStart(fid)
        except dbus.DBusException as e:
            self._fail(str(e.get_dbus_message()))

    def on_enroll_status(self, result, done):
        result = str(result)
        msg, kind = ENROLL_MSG.get(result, (result, "muted"))
        if result == "enroll-stage-passed":
            self.cur_stage = min(self.cur_stage + 1, self.stages)
            self.progress.set_fraction(self.cur_stage / self.stages)
            self.progress.set_text(f"{self.cur_stage} / {self.stages}")
        self._set_status(msg, kind)
        if done:
            try:
                self.dev.EnrollStop()
            except dbus.DBusException:
                pass
            self._release()
            if result == "enroll-completed":
                self.progress.set_fraction(1.0)
                self.progress.set_text("done")
                self.hint.set_text("You can enroll another finger, or test it with Verify.")
            self._set_busy(False)
            self.refresh_enrolled()

    # --------------------------------------------------------------- verify
    def on_verify(self, _btn):
        fid = self.selected_finger()
        if not self.dev:
            return
        if not self._claim():
            return
        enrolled = self.enrolled_set()
        target = fid if fid in enrolled else "any"
        self._set_busy(True)
        self.progress.set_fraction(0.0)
        self.progress.set_text("")
        self._set_status("Touch the reader to verify…", "warn")
        self.hint.set_text("")
        try:
            self.dev.VerifyStart(target)
        except dbus.DBusException as e:
            self._fail(str(e.get_dbus_message()))

    def on_verify_status(self, result, done):
        result = str(result)
        msg, kind = VERIFY_MSG.get(result, (result, "muted"))
        self._set_status(msg, kind)
        if done:
            try:
                self.dev.VerifyStop()
            except dbus.DBusException:
                pass
            self._release()
            self._set_busy(False)

    # --------------------------------------------------------------- cancel
    def on_cancel(self, _btn):
        try:
            self.dev.EnrollStop()
        except dbus.DBusException:
            pass
        try:
            self.dev.VerifyStop()
        except dbus.DBusException:
            pass
        self._release()
        self._set_busy(False)
        self._set_status("Cancelled.", "muted")
        self.progress.set_text("")
        self.progress.set_fraction(0.0)

    def _fail(self, detail):
        self._release()
        self._set_busy(False)
        self._set_status("Operation failed.", "err")
        self.foot.set_text(detail)

    # --------------------------------------------------------------- delete
    def on_delete(self, _btn):
        fid = self.selected_finger()
        if not self.dev or not fid:
            return
        if not self._claim():
            return
        try:
            # Per-finger delete via the modern API if available, else delete all.
            self.dev.DeleteEnrolledFinger(fid)
            self._set_status(f"Deleted {LABELS[fid]}.", "muted")
        except dbus.DBusException:
            try:
                self.dev.DeleteEnrolledFinger2(fid)
                self._set_status(f"Deleted {LABELS[fid]}.", "muted")
            except dbus.DBusException as e:
                self._set_status("Could not delete that finger.", "err")
                self.foot.set_text(str(e.get_dbus_message()))
        self._release()
        self.refresh_enrolled()

    def on_delete_all(self, _btn):
        if not self.dev:
            return
        if not self._claim():
            return
        try:
            self.dev.DeleteEnrolledFingers2()
        except dbus.DBusException:
            try:
                self.dev.DeleteEnrolledFingers("")
            except dbus.DBusException as e:
                self._set_status("Could not clear prints.", "err")
                self.foot.set_text(str(e.get_dbus_message()))
        self._release()
        self._set_status("All prints deleted.", "muted")
        self.refresh_enrolled()

    # -------------------------------------------------------------- enrolled
    def enrolled_set(self):
        if not self.dev:
            return set()
        try:
            return set(str(x) for x in self.dev.ListEnrolledFingers(""))
        except dbus.DBusException:
            return set()

    def refresh_enrolled(self):
        enrolled = self.enrolled_set()
        for fid, row in self.rows.items():
            row.badge.set_text("● enrolled" if fid in enrolled else "")
        n = len(enrolled)
        self.hint.set_text(
            f"{n} finger{'s' if n != 1 else ''} enrolled."
            if n
            else "No fingers enrolled yet."
        )


def main():
    DBusGMainLoop(set_as_default=True)
    win = FingerprintApp()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
