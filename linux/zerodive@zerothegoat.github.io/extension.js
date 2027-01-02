// What ZeroDive has to know about the desktop and no program can find out on Wayland: the windows, the pointer, and a press of Esc.
// zerodive/linux.py is the other end. Nothing here runs unless it is called, apart from counting what is copied.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const NAME = 'io.github.zerothegoat.ZeroDive.Shell';
const PATH = '/io/github/zerothegoat/ZeroDive/Shell';
const FACE = `<node><interface name="${NAME}">
  <method name="Look"><arg type="s" direction="out"/></method>
  <method name="Do"><arg type="t" direction="in"/><arg type="s" direction="in"/><arg type="ai" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Esc"><arg type="b" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Write"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Copied"><arg type="s" direction="out"/></method>
</interface></node>`;

const MENUS = new Set([Meta.WindowType.DROPDOWN_MENU, Meta.WindowType.POPUP_MENU, Meta.WindowType.COMBO, Meta.WindowType.MENU]);
const SECRET = 'x-kde-passwordManagerHint';          // password managers mark what they copy with it

const rect = r => [r.x, r.y, r.x + r.width, r.y + r.height];

export default class ZeroDive extends Extension {
    enable() {
        this._copies = 0;
        this._escs = 0;
        this._grab = 0;
        this._caller = 0;
        this._selection = global.display.get_selection();
        this._copying = this._selection.connect('owner-changed', (_s, type) => {
            if (type === Meta.SelectionType.SELECTION_CLIPBOARD)
                this._copies++;
        });
        this._pressed = global.display.connect('accelerator-activated', (_d, action) => {
            if (this._grab && action === this._grab)
                this._escs++;
        });
        this._out = Gio.DBusExportedObject.wrapJSObject(FACE, this);
        this._out.export(Gio.DBus.session, PATH);
        this._name = Gio.bus_own_name_on_connection(Gio.DBus.session, NAME, Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        this._watch(false);
        Gio.bus_unown_name(this._name);
        this._out.unexport();
        this._selection.disconnect(this._copying);
        global.display.disconnect(this._pressed);
        this._out = this._selection = null;
    }

    _windows() {
        // Bottom to top, as they are painted. A menu is a window of its own.
        return global.get_window_actors().map(actor => actor.meta_window).filter(w => w);
    }

    Look() {
        const [x, y, held] = global.get_pointer();
        const tracker = Shell.WindowTracker.get_default();
        const here = global.workspace_manager.get_active_workspace();
        const windows = this._windows().reverse().map(w => ({
            id: w.get_id(),
            title: w.get_title() ?? '',
            cls: w.get_wm_class() ?? '',
            app: tracker.get_window_app(w)?.get_name() ?? '',
            pid: w.get_pid(),
            rect: rect(w.get_frame_rect()),
            paper: rect(w.get_buffer_rect()),
            small: w.minimized,
            big: w.is_maximized ? w.is_maximized() || w.is_fullscreen() : w.get_maximized() === Meta.MaximizeFlags.BOTH || w.is_fullscreen(),
            here: w.located_on_workspace(here),
            menu: MENUS.has(w.get_window_type()) || w.is_override_redirect(),
            plain: !w.is_skip_taskbar() && w.get_window_type() !== Meta.WindowType.DESKTOP,
            desk: w.get_window_type() === Meta.WindowType.DESKTOP,
        }));
        const screens = Main.layoutManager.monitors.map((m, i) => ({
            rect: rect(m), room: rect(Main.layoutManager.getWorkAreaForMonitor(i)), main: i === Main.layoutManager.primaryIndex,
        }));
        return JSON.stringify({
            windows, screens, pointer: [x, y], held,
            front: global.display.focus_window?.get_id() ?? 0,
            shell: Main.overview.visible || Main.modalCount > 0,
            idle: global.backend.get_core_idle_monitor().get_idletime(),
            copies: this._copies, escs: this._escs,
        });
    }

    Do(id, what, numbers) {
        const w = this._windows().find(x => x.get_id() === id);
        if (!w)
            return false;
        const now = global.get_current_time();
        if (what === 'activate') {
            Main.activateWindow(w, now);
        } else if (what === 'minimize') {
            w.minimize();
        } else if (what === 'maximize') {
            w.maximize(Meta.MaximizeFlags.BOTH);
        } else if (what === 'close') {
            w.delete(now);
        } else if (what === 'place' && numbers.length === 4) {
            const [l, t, r, b] = numbers;
            w.unmaximize(Meta.MaximizeFlags.BOTH);
            w.move_resize_frame(true, l, t, r - l, b - t);
        } else {
            return false;
        }
        return true;
    }

    // While it is on, Esc comes here and not to the program in front. When the one who asked for it is gone, it is off again.
    EscAsync([on], call) {
        const done = this._watch(on);
        if (done)
            this._caller = Gio.bus_watch_name_on_connection(Gio.DBus.session, call.get_sender(), Gio.BusNameWatcherFlags.NONE, null, () => this._watch(false));
        call.return_value(new GLib.Variant('(b)', [done]));
    }

    _watch(on) {
        if (this._caller) {
            Gio.bus_unwatch_name(this._caller);
            this._caller = 0;
        }
        if (on && !this._grab) {
            this._grab = global.display.grab_accelerator('Escape', Meta.KeyBindingFlags.IGNORE_AUTOREPEAT);
            if (this._grab)
                Main.wm.allowKeybinding(Meta.external_binding_name_for_action(this._grab), Shell.ActionMode.ALL);
        } else if (!on && this._grab) {
            global.display.ungrab_accelerator(this._grab);
            this._grab = 0;
        }
        return !!this._grab;
    }

    // Text that is not on the keyboard goes the way of the screen keyboard. False when no text field has the keyboard.
    Write(text) {
        if (!Main.inputMethod?.currentFocus)
            return false;
        Main.inputMethod.commit(text);
        return true;
    }

    CopiedAsync(_args, call) {
        const answer = text => call.return_value(new GLib.Variant('(s)', [text ?? '']));
        const board = St.Clipboard.get_default();
        if (board.get_mimetypes(St.ClipboardType.CLIPBOARD).includes(SECRET))
            answer('');
        else
            board.get_text(St.ClipboardType.CLIPBOARD, (_b, text) => answer(text));
    }
}
