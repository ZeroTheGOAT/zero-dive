// What ZeroDive has to know about the desktop and no program can find out on Wayland: the windows, the pointer, and that the user
// presses Esc while a task runs. zerodive/linux.py is the other end. Which other keys are pressed is never told, only when the last input came.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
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
  <method name="Watch"><arg type="b" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Shortcuts"><arg type="b" direction="in"/><arg type="ab" direction="out"/></method>
  <method name="Own"><arg type="t" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Write"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Copied"><arg type="s" direction="out"/></method>
  <signal name="Shortcut"><arg type="b"/></signal>
</interface></node>`;

const SHORTCUTS = ['<Control><Alt>g', '<Control><Alt><Shift>g'];
const MENUS = new Set([Meta.WindowType.DROPDOWN_MENU, Meta.WindowType.POPUP_MENU, Meta.WindowType.COMBO, Meta.WindowType.MENU]);
const SECRET = 'x-kde-passwordManagerHint';          // password managers mark what they copy with it
const rect = r => [r.x, r.y, r.x + r.width, r.y + r.height];

// ZeroDive's own windows. GNOME paints a part of the screen for a stream once more by itself, and they are left out of that, so that
// ZeroDive does not take its own drawings for a change on the screen. And they can let the mouse through to what lies under them.
let painting = false;
const Own = GObject.registerClass(class ZeroDiveOwn extends Clutter.Effect {
    vfunc_paint(node, context, flags) {
        if (painting)
            super.vfunc_paint(node, context, flags);
    }
});
const all = actor => [actor, ...actor.get_children().flatMap(all)];
const xid = w => w.get_client_type() === Meta.WindowClientType.X11 ? parseInt(w.get_description(), 16) || 0 : 0;

export default class ZeroDive extends Extension {
    enable() {
        this._copies = this._escs = this._esc = 0;
        this._worker = null;
        this._grabs = [];
        this._callers = new Map();
        this._again = 0;
        this._own = new Map();
        this._made = global.display.connect('window-created', (_d, w) => {
            this._mark(w);
            if (this._own.has(xid(w)))
                this._kept = [global.display.focus_window, GLib.get_monotonic_time()];
        });
        this._kept = [null, 0];
        this._selection = global.display.get_selection();
        this._copying = this._selection.connect('owner-changed', (_s, type) => {
            if (type === Meta.SelectionType.SELECTION_CLIPBOARD)
                this._copies++;
        });
        this._pressed = global.display.connect('accelerator-activated', (_d, action) => {
            if (this._esc && action === this._esc)
                this._escs++;
            const n = this._grabs.indexOf(action);
            if (n >= 0)
                this._out.emit_signal('Shortcut', new GLib.Variant('(b)', [n === 1]));
        });
        this._focus = global.display.connect('notify::focus-window', () => {
            // When an X11 window appears, GNOME may take the keyboard from everybody. One of ours must not do that to the user.
            const [had, since] = this._kept;
            if (!global.display.focus_window && had && GLib.get_monotonic_time() - since < 300000) {
                this._kept = [null, 0];
                GLib.idle_add(GLib.PRIORITY_HIGH, () => {
                    if (!global.display.focus_window && !had.minimized && this._windows().includes(had))
                        had.focus(global.get_current_time());
                    return GLib.SOURCE_REMOVE;
                });
            }
            this._grabEsc();
        });
        this._paints = [
            global.stage.connect('before-paint', () => (painting = true)),
            global.stage.connect('after-paint', () => (painting = false)),
        ];
        this._out = Gio.DBusExportedObject.wrapJSObject(FACE, this);
        this._out.export(Gio.DBus.session, PATH);
        this._name = Gio.bus_own_name_on_connection(Gio.DBus.session, NAME, Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        for (const [watch] of this._callers.values())
            Gio.bus_unwatch_name(watch);
        this._callers.clear();
        this._watch(false);
        this._shortcuts(false);
        for (const actor of global.get_window_actors())
            actor.remove_effect_by_name('zerodive');
        this._own.clear();
        if (this._again)
            GLib.source_remove(this._again);
        global.display.disconnect(this._made);
        this._paints.forEach(id => global.stage.disconnect(id));
        Gio.bus_unown_name(this._name);
        this._out.unexport();
        this._selection.disconnect(this._copying);
        global.display.disconnect(this._pressed);
        global.display.disconnect(this._focus);
        this._out = this._selection = this._kept = null;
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
            xid: xid(w),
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
            last: Math.round(GLib.get_monotonic_time() / 1000) - global.backend.get_core_idle_monitor().get_idletime(),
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
            w.set_maximize_flags ? w.maximize() : w.maximize(Meta.MaximizeFlags.BOTH);         // without a number since GNOME 49
        } else if (what === 'close') {
            w.delete(now);
        } else if (what === 'raise') {
            w.raise();
        } else if (what === 'place' && numbers.length === 4) {
            const [l, t, r, b] = numbers;
            w.set_maximize_flags ? w.unmaximize() : w.unmaximize(Meta.MaximizeFlags.BOTH);
            w.move_resize_frame(true, l, t, r - l, b - t);
        } else {
            return false;
        }
        return true;
    }

    // One of ZeroDive's own windows, and whether the mouse goes through it. It holds also when the window is hidden and shown again,
    // which makes a new one of it for GNOME.
    OwnAsync([id, through], call) {
        const sender = call.get_sender();
        this._own.set(id, {through, sender});
        this._windows().filter(w => xid(w) === id).forEach(w => this._mark(w));
        if (!this._callers.has(sender)) {
            this._untilGone(call, sender, () => {
                for (const [n, own] of this._own) {
                    if (own.sender === sender)
                        this._own.delete(n);
                }
                this._callers.delete(sender);
            });
        }
        call.return_value(new GLib.Variant('(b)', [true]));
    }

    _mark(w) {
        const own = this._own.get(xid(w));
        const actor = w.get_compositor_private();
        if (!own || !actor)
            return;
        if (!actor.get_effect('zerodive')) {
            actor.add_effect_with_name('zerodive', new Own());
            actor.connect('child-added', () => this._through(actor, this._own.get(xid(w))?.through ?? false));       // its content comes later
        }
        this._through(actor, own.through);
    }

    _through(actor, on) {
        const parts = all(actor).slice(1).filter(a => a.reactive === on);
        if (!parts.length)
            return;
        parts.forEach(a => (a.reactive = !on));
        if (on || this._again)
            return;
        // GNOME may still be busy with the click that went through, so this is looked at three times.
        let times = 0;
        this._lookAgain();
        this._again = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 40, () => {
            this._lookAgain();
            if (++times < 3)
                return GLib.SOURCE_CONTINUE;
            this._again = 0;
            return GLib.SOURCE_REMOVE;
        });
    }

    // GNOME remembers what lies under a resting pointer. When that is no longer true, it looks again once that one stops taking the mouse.
    _lookAgain() {
        const [x, y, held] = global.get_pointer();
        const there = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
        if (held & (Clutter.ModifierType.BUTTON1_MASK | Clutter.ModifierType.BUTTON2_MASK | Clutter.ModifierType.BUTTON3_MASK))
            return;
        for (const a of global.get_window_actors().flatMap(all).filter(b => b.has_pointer && b.reactive && b !== there)) {
            a.reactive = false;
            a.reactive = true;
        }
    }

    // When the program that asked for something is gone, it ends by itself.
    _untilGone(call, key, end) {
        const before = this._callers.get(key);
        if (before)
            Gio.bus_unwatch_name(before[0]);
        this._callers.delete(key);
        if (end)
            this._callers.set(key, [Gio.bus_watch_name_on_connection(Gio.DBus.session, call.get_sender(), Gio.BusNameWatcherFlags.NONE, null, end)]);
    }

    // While a task runs, Esc comes here and not to the program in front. ZeroDive's own windows still get it: there it closes the settings.
    WatchAsync([on, pid], call) {
        this._watch(on, pid);
        this._untilGone(call, 'watch', on ? () => this._watch(false) : null);
        call.return_value(new GLib.Variant('(b)', [on]));
    }

    _watch(on, pid = 0) {
        this._worker = on ? pid : null;
        this._grabEsc();
    }

    _grabEsc() {
        const wanted = this._worker !== null && global.display.focus_window?.get_pid() !== this._worker;
        if (wanted && !this._esc) {
            this._esc = global.display.grab_accelerator('Escape', Meta.KeyBindingFlags.IGNORE_AUTOREPEAT);
            if (this._esc)
                Main.wm.allowKeybinding(Meta.external_binding_name_for_action(this._esc), Shell.ActionMode.ALL);
        } else if (!wanted && this._esc) {
            global.display.ungrab_accelerator(this._esc);
            this._esc = 0;
        }
    }

    // Ctrl+Alt+G and the same with Shift. Tells for each whether it could be had.
    ShortcutsAsync([on], call) {
        const had = this._shortcuts(on);
        this._untilGone(call, 'shortcuts', on ? () => this._shortcuts(false) : null);
        call.return_value(new GLib.Variant('(ab)', [had]));
    }

    _shortcuts(on) {
        this._grabs.filter(g => g).forEach(g => global.display.ungrab_accelerator(g));
        this._grabs = on ? SHORTCUTS.map(keys => global.display.grab_accelerator(keys, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT)) : [];
        for (const g of this._grabs.filter(x => x))
            Main.wm.allowKeybinding(Meta.external_binding_name_for_action(g), Shell.ActionMode.ALL);
        return this._grabs.map(g => !!g);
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
