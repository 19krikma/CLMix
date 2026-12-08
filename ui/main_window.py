import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
import ipaddress
import errno
import threading
import queue
import re
import select
import socket
import sys
import json
import math
import time
import zlib
from pathlib import Path

import sv_ttk
from pythonosc.osc_bundle import OscBundle
from pythonosc.osc_bundle import ParseError as BundleParseError
from pythonosc.osc_message import OscMessage, ParseError
from pythonosc.osc_message_builder import OscMessageBuilder
from pythonosc.parsing import osc_types

from services import autostart, osc_text, updater
from services.backup_store import BackupStore
from services.chat_log import (
    KIND_USER, KIND_TECH, KIND_VOICE, ChatLog, normalize_tech_names, tech_name_for,
)
from services.companion_bridge import (
    CompanionBridge, normalize_settings,
)
from services.digico_bridge import CAPTURE_DIR, DigicoAppBridge
from services.log_store import (
    capture, install_crash_logging, log, log_store,
)
from services.network_info import list_ipv4_interfaces, source_ip_for
from services.preset_store import PresetStore
from services.remote_server import RemoteServer
from services.strips import STRIP_KINDS, is_stereo_mode, strip_of
from services import sos_options
from services import live_text_web, voice_highlights, voice_to_text

# Before anything parses a datagram: the console does not always send
# UTF-8, and python-osc's UnicodeDecodeError is not a ParseError, so
# without this one badly-encoded channel name ends the worker thread and
# the connection with it. See services/osc_text.py.
osc_text.install()
from services.traffic_analyzer import IN, OUT, analyzer
from services.update_checker import check_for_update
from services.user_store import UserStore
from ui.app_icon import ICON_PNG_BASE64
from ui.about_window import AboutWindow
from ui.analyzer_window import AnalyzerWindow
from ui.access_window import AccessPanel
from ui.aux_window import AuxPanel
from ui.backup_window import BackupWindow
from ui.logs_window import LogsWindow, open_folder
from ui.phones_window import PhonesWindow
from ui.presets_window import PresetsWindow
from ui.copy_to_window import CopyToWindow
from ui.show_backup_window import ShowBackupWindow
from ui.sos_window import SosWindow
from ui.chat_window import ChatWindow
from ui.startup_section import StartupSection
from ui.sos_section import SosSection
from ui.chat_name_section import ChatNameSection
from ui.voice_section import VoiceSection
from ui.live_web_section import LiveWebPanel
from ui.voice_live_window import VoiceLiveWindow
from ui.chat_toast import ChatToast, DesktopNotifier
from ui.companion_window import CompanionPanel
from version import VERSION

SETTINGS_PATH = Path.home() / ".clmix.json"

# Passed to tk.Tk(className=...) - see the comment where it is used. Tk
# capitalizes only the first letter, so the WM_CLASS this actually produces
# is "Clmix", which is the spelling packaging/linux/clmix.desktop matches.
WM_CLASS_NAME = "CLMix"

# Startup window size, and also its minimum - see MainWindow.__init__.
# Only a placeholder until MainWindow._fit_window_size measures the real
# size from the info bar, the sidebar and the biggest page. The height is
# also a floor for the mixer's shortest fader.
WINDOW_WIDTH = 990
WINDOW_HEIGHT = 500

# How long after launch the update check fires. Late enough to stay out of
# the way of connecting to the mixer, which is what the operator actually
# opened the app to do.
STARTUP_UPDATE_CHECK_MS = 5000

# How long after launch "Connect on Launch" fires. Long enough for the
# window to be up and drawn first, so the connection's own status line is
# on screen before it starts changing - and short enough that a machine
# booted into this app is talking to the console by the time anyone walks
# up to it.
CONNECT_ON_LAUNCH_MS = 700


# Addresses worth keeping in the in-memory cache, mirroring the
# webmixer Node server's maybeCacheResponse() address list.
CACHEABLE_ADDRESSES = [
    re.compile(r"^/Console/Input_Channels$"),
    re.compile(r"^/Console/Input_Channels/modes$"),
    re.compile(r"^/Console/Aux_Outputs/modes$"),
    re.compile(r"^/Console/Group_Outputs/modes$"),
    re.compile(r"^/Aux_Outputs/\d+/Buss_Trim/name$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/name$"),
    re.compile(r"^/Input_Channels/\d+/Aux_Send/\d+/send_level$"),
    re.compile(r"^/Input_Channels/\d+/Aux_Send/\d+/send_pan$"),
    re.compile(r"^/Input_Channels/\d+/Aux_Send/\d+/send_on$"),

    # The channel's own fader, mute and pan - the main mix rather than
    # any one send. Nothing on the desktop reads these; they are here for
    # the phone's Full Mixer Control mode, which rides them the way the
    # aux screens ride the sends above.
    re.compile(r"^/Input_Channels/\d+/fader$"),
    re.compile(r"^/Input_Channels/\d+/mute$"),
    re.compile(r"^/Input_Channels/\d+/Panner/pan$"),

    # Head-amp gain, digital trim and 48V, for Full Mixer Control's
    # channel input sheet.
    re.compile(r"^/Input_Channels/\d+/Channel_Input/analog_gain$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/trim$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/phantom$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/phase$"),

    # The alternate input slot and the switch between it and the main.
    re.compile(r"^/Input_Channels/\d+/Channel_Input/alt_analog_gain$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/alt_phantom$"),
    re.compile(r"^/Input_Channels/\d+/Channel_Input/main/alt_in$"),

    # EQ, filters and dynamics, for Full Mixer Control's strip thumbnails
    # and its EQ and Dynamics screens (_eq_state / _dyn_state in
    # services/remote_server.py). The gain-reduction meters under
    # Dynamics carry no value and are left out.
    re.compile(r"^/Input_Channels/\d+/EQ/[^/]+$"),
    re.compile(r"^/Input_Channels/\d+/Filters/[^/]+$"),
    re.compile(r"^/Input_Channels/\d+/Dynamics/(?!GR_meter)[^/]+$"),

    # The channel delay and the two insert points, for Full Mixer
    # Control's input sheet and its INS A / INS B.
    re.compile(r"^/Input_Channels/\d+/Channel_Delay/[^/]+$"),
    re.compile(r"^/Input_Channels/\d+/Insert/[^/]+$"),

    # Every other kind of strip a bank can put on a fader - DCAs,
    # groups (the master among them), auxes, matrices and multis - for
    # Full Mixer Control: its fader, mute and name. See services/strips.py.
    re.compile(r"^/(Control_Groups|Group_Outputs|Aux_Outputs|Matrix_Outputs|Multis)/\d+/(fader|mute)$"),
    re.compile(r"^/(Control_Groups|Multis)/\d+/name$"),
    re.compile(r"^/(Group_Outputs|Matrix_Outputs)/\d+/Buss_Trim/name$"),

    # A bus's EQ, dynamics, hard mute and insert in/outs - groups, auxes
    # and matrices - for Full Mixer Control's thumbnails, strip buttons
    # and its EQ and Dynamics screens, as the input ones above.
    re.compile(r"^/(Group_Outputs|Aux_Outputs|Matrix_Outputs)/\d+/EQ/(?!GR_meter)[^/]+$"),
    re.compile(r"^/(Group_Outputs|Aux_Outputs|Matrix_Outputs)/\d+/Dynamics/(?!GR_meter)[^/]+$"),
    re.compile(r"^/(Group_Outputs|Aux_Outputs|Matrix_Outputs)/\d+/hard_mute$"),
    re.compile(r"^/(Group_Outputs|Aux_Outputs|Matrix_Outputs)/\d+/Insert/insert_[AB]_in$"),
]

# The strip kinds a bank can carry besides inputs that Full Mixer Control
# shows. Kept in bank_layout as (kind, number) beside the input channels.
LAYOUT_STRIP_KINDS = ("Input_Channels",) + tuple(STRIP_KINDS)

RENAME_SNAPSHOT_PATTERN = re.compile(r"^/Snapshots/Rename_Snapshot/(\d+)$")

# 1 when the sound tech opens an aux on the surface (aux on the faders,
# to edit its mix), 0 when they close it again. See
# MixerWorker.tech_editing_aux.
SENDS_TO_FADERS_PATTERN = re.compile(r"^/Aux_Outputs/(\d+)/sends_to_faders$")

# The console's word that a channel's input was patched or unpatched.
# For the alt slot, the burst that ends in input_type says which
# (captured on channel 18, 2026-10-23 and 2026-10-24, patching and
# removing an ALT route from the surface):
#
#   ALT route set      alt_analog_gain, alt_phantom, input_type
#   ALT route removed  input_type alone
#
# Switching Main/ALT sends the very same shapes - the alt values and
# input_type going to ALT, input_type alone coming back to Main - so a
# bare input_type is only taken as the route going when the channel was
# on Main and was not just switched (main/alt_in changing, or a phone
# setting it, within BURST_SECONDS). Coming back from ALT is not a
# route going.
#
# The main slot does the same with its own values (analog_gain, phantom,
# input_type 2.0 when patched, input_type 0.0 alone when removed - see
# PROTOCOL.md). So an input_type that follows the channel's alt values
# within BURST_SECONDS means an alt route was patched; one that follows
# the main values, or reads 0.0 straight after a 2.0, is the main route
# coming or going; and one with neither means the alt route was removed.
# Head-amp values the server asked for itself are not part of any burst
# - see _queries_pending.
# The result is MixerWorker.alt_routed, which is what lets a phone press
# ALT. Nothing on the wire says whether a route patched before CLMix
# connected is there, so until the channel is patched again it reads as
# having none. Which slot is live is a separate thing, main/alt_in.
INPUT_TYPE_PATTERN = re.compile(
    r"^/Input_Channels/(\d+)/Channel_Input/input_type$"
)
ALT_IN_PATTERN = re.compile(
    r"^/Input_Channels/(\d+)/Channel_Input/main/alt_in$"
)
HEAD_AMP_PATTERN = re.compile(
    r"^/Input_Channels/(\d+)/Channel_Input/(alt_)?(?:analog_gain|phantom)$"
)
BURST_SECONDS = 0.5
# How long a head-amp query of ours is waited on. The desk answers within
# milliseconds; one it never answers must not go on swallowing real
# bursts on that channel.
QUERY_SECONDS = 0.5

# What an input_type re-reads - see INPUT_TYPE_PATTERN. Not the alt
# head amp: its values come in the burst itself when a route is patched.
INPUT_STATE_LEAVES = ("main/alt_in", "analog_gain", "phantom")

# The console broadcasts these immediately when a snapshot is recalled
# (from the surface or the recall list), with the new snapshot number
# embedded in the address itself rather than as an argument - and they
# arrive faster than the console re-broadcasting /Snapshots/Current_Snapshot.
SNAPSHOT_CHANGED_PATTERN = re.compile(
    r"^/Snapshots/(?:Change_Surface_Snapshot|Recall_Snapshot)/(\d+)$"
)


# How a worker with two connections to the console uses them - see
# MixerWorker._route. "failover": everything goes down Connection 1, and
# down Connection 2 only while 1 is not answering. "balanced": both carry
# traffic, each OSC address always on the same one so that the writes to
# one control never overtake each other.
LINK_FAILOVER = "failover"
LINK_BALANCED = "balanced"
LINK_MODES = {LINK_FAILOVER: "Fail Over", LINK_BALANCED: "Balanced"}


class WakingQueue(queue.Queue):
    """The command queue, plus a socket that turns readable on every put.

    MixerWorker sleeps in select() on its receive socket for up to 0.1s
    at a time and only sends what is queued once it wakes, so a fader
    moved on the desktop or a phone could sit here for most of that
    before reaching the console - up to 100ms whenever the desk was
    quiet, which is what made controls feel laggy. Putting this socket
    in the same select() wakes the worker the moment there is something
    to send. A self-pipe rather than a Condition because the worker is
    waiting on sockets, and select() on Windows takes nothing else.
    """

    def __init__(self):
        super().__init__()
        self._wake_recv, self._wake_send = socket.socketpair()
        self._wake_recv.setblocking(False)
        self._wake_send.setblocking(False)

    def put(self, item, block=True, timeout=None):
        super().put(item, block, timeout)

        try:
            self._wake_send.send(b"\0")
        except OSError:
            # Buffer full (BlockingIOError is an OSError): the worker
            # already has wake-ups waiting, so one more adds nothing.
            pass

    def wake_socket(self):
        return self._wake_recv

    def clear_wake(self):
        """Swallow pending wake-ups - called once the worker is awake and
        about to drain the queue anyway."""
        try:
            while self._wake_recv.recv(4096):
                pass
        except OSError:
            pass


class MixerLink:
    """One OSC connection to the console: where it is, the two sockets,
    and whether it is answering. The console sees each as a device of its
    own in its External Control setup, so a second one needs its own
    pair of ports there."""

    def __init__(self, name, ip, send_port, recv_port, bind_ip=None):
        self.name = name
        self.ip = ip
        self.send_port = send_port
        self.recv_port = recv_port
        self.bind_ip = bind_ip or None

        self.send_sock = None
        self.recv_sock = None
        # Why it could not be opened, if it could not - the session then
        # runs on the other connection alone.
        self.failed = None
        # Answering within MixerWorker.HEARTBEAT_TIMEOUT_SECONDS.
        self.up = True
        self.last_received_at = 0.0
        self.last_heartbeat_sent_at = 0.0

    @property
    def open(self):
        return self.send_sock is not None and self.recv_sock is not None


class MixerWorker(threading.Thread):

    # A datagram arriving on the second connection that the first
    # delivered within this long is the console's copy of the same
    # message, and is dropped - see _is_duplicate.
    DUPLICATE_WINDOW_SECONDS = 0.25
    # Most datagrams remembered for that, as a backstop to the pruning.
    DUPLICATE_MEMORY = 20000

    # How often to poll the mixer for a sign of life, and how long to go
    # without any reply before treating the connection as dead - UDP has
    # no built-in "connection lost" notification, so this is the only way
    # to notice the mixer went away (power loss, cable pull, network
    # drop) rather than just sitting there silently disconnected.
    HEARTBEAT_INTERVAL_SECONDS = 3.0
    HEARTBEAT_TIMEOUT_SECONDS = 10.0

    # How long a boot query goes unanswered before it is sent again. UDP
    # promises no delivery, so a dropped request has to be retried or the
    # load stalls at that parameter forever - but retrying on every
    # inbound message (which is what having no in-flight tracking
    # amounted to) turned each surplus message into a duplicate of every
    # remaining query. Long enough that a LAN round trip never trips it,
    # short enough that a real loss is not noticeable.
    BOOT_RETRY_SECONDS = 0.5

    # Ceiling on how many meter slots to ask the console for at once.
    # The only hard evidence is the official client using 12; no maximum
    # is documented, so this is a deliberately generous guess that still
    # refuses to ask for something absurd when several phones each pick a
    # different bank. Sources are filled desktop-first, so overflow costs
    # a phone its meters, never the operator at the desk.
    MAX_METER_SLOTS = 64

    # Meter wire format, reverse-engineered from captures of the official
    # DiGiCo client - see docs/mixer_protocol/PROTOCOL.md "Metering".
    # Each /Meters/values int packs two 8-bit fields (the middle byte is
    # always zero): peak in the high byte, RMS in the low byte. A field is
    # simply dB below zero - 24 means -24 dB - quantised to 3 dB steps,
    # which is why every observed value is a multiple of 3. Across both
    # reference captures the fields take every multiple of 3 from 6 to 60
    # and then nothing until 126, so -60 dB is the bottom of the scale
    # (matching the console's own printed meter scale) and 126 is a
    # no-signal sentinel rather than a measurement.
    METER_FLOOR_FIELD = 126
    METER_FLOOR_DB = -60.0

    # /Console/Input_Channels/modes and /Console/Aux_Outputs/modes carry
    # one entry per channel/bus: 1 is mono, 2 is stereo. Those two lists
    # hold nothing else - the app's own parameter dictionary gives both a
    # range of 1..2 (docs/mixer_protocol/PROTOCOL.md, "Console topology").
    #
    # That is not true of every modes list. /Console/Group_Outputs/modes,
    # /Console/Monitoring/modes and /Console/Solo/modes all run 1..6:
    # a group output can be LCR or wider, and "== 2" would read those as
    # mono - i.e. as having no second leg at all, which is the one answer
    # that is certainly wrong. So _mode_is_stereo takes each list's range
    # and services.strips.is_stereo_mode reads anything over 1 as having
    # a right leg on the wider ones.
    #
    # For an input channel this decides metering: a stereo channel meters
    # as two independent legs, each on its own subscription slot, while a
    # mono one has only a left leg. The console exposes
    # .../post_meter/right on every channel regardless, so the modes list
    # - not the address space - is what says whether the right leg
    # carries anything.
    #
    # For an aux bus it decides whether send_pan means anything at all:
    # a mono bus sums to one leg, so panning a send into it is a no-op.
    # The console accepts and echoes the write either way, which is
    # exactly why the mode has to be consulted rather than inferred from
    # how the bus responds.
    METER_LEGS_MONO = ("left",)
    METER_LEGS_STEREO = ("left", "right")

    # How often the meter stream gets one summary line, for when the
    # Logs window has turned meter capture off. Meters are the only
    # traffic voluminous enough (~30Hz) to be worth turning down, and
    # even then they are counted rather than ignored, so the log can
    # still answer whether the console is metering at all and whether it
    # is answering with slots nobody subscribed.
    METER_LOG_INTERVAL_SECONDS = 5.0

    # How far into nested bundles to keep unpacking. The console has
    # never been seen to send a bundle at all, let alone a nested one,
    # so this is only here to keep a malformed datagram from recursing
    # without end - the log says when it stops rather than pretending
    # the contents were read.
    MAX_BUNDLE_DEPTH = 8

    # How many of a datagram's own bytes to put in the log beside the
    # decoded form. Enough to read an address, its type tags and the
    # first arguments off the wire, short enough that one long name list
    # cannot dump kilobytes of hex into the file.
    RAW_PREVIEW_BYTES = 96

    # Receive buffer for the console's replies. The OS default (~208 KB on
    # Linux, less on Windows) holds only a couple of hundred small
    # datagrams, and the console answers a whole-strip query with a burst
    # of about that many - so a Show Backup reading several strips at
    # once lost the tail of each burst before this loop could drain it.
    # The OS may cap what it grants (Linux: net.core.rmem_max); less is
    # still better than the default, and failing to set it is harmless.
    RECV_BUFFER_BYTES = 4 * 1024 * 1024

    # Send buffer, for the same reason as the receive one and with the
    # same caveats. A restore writes thousands of small datagrams, and
    # where Linux would block until there was room, Windows fails the
    # sendto() outright with WSAENOBUFS.
    SEND_BUFFER_BYTES = 1024 * 1024

    # Socket errors that mean "no room for this datagram right now"
    # rather than anything being wrong with it, so the send is worth
    # retrying. Windows puts the raw WSA codes in errno (10055 =
    # WSAENOBUFS, 10035 = WSAEWOULDBLOCK), which are not the errno
    # module's POSIX values, so both spellings are listed.
    SEND_RETRY_ERRNOS = frozenset({
        errno.ENOBUFS, errno.EWOULDBLOCK, errno.EAGAIN, 10055, 10035,
    })

    # What to wait before each retry. The OS send queue drains in
    # microseconds, so the first wait almost always covers it; the
    # later ones only matter to an adapter that is genuinely wedged.
    SEND_RETRY_WAITS = (0.005, 0.02, 0.05, 0.1)

    # How many datagrams may go out back to back before the loop pauses
    # for SEND_BURST_GAP. A restore hands over its writes in paced
    # batches, but _drain_commands collects everything that piled up
    # during one pass of the loop and would otherwise fire the lot at
    # line rate - undoing that pacing, and filling the OS send queue
    # (WSAENOBUFS) as well as risking the console's receive buffer.
    # Ordinary traffic never reaches this in one pass, so it costs
    # nothing outside a restore.
    SEND_BURST = 64
    SEND_BURST_GAP = 0.002

    def __init__(self, mixer_ip, send_port, recv_port,
                 command_queue, message_queue, bind_ip=None,
                 second_link=None, link_mode=LINK_FAILOVER):
        # Named, so its lines in the log file read [MixerWorker].
        super().__init__(daemon=True, name="MixerWorker")

        # Connection 1's. Kept as attributes of their own because the
        # DiGiCo App bridge, the Analyzer and the info bar all describe
        # the console by its first connection.
        self.mixer_ip = mixer_ip
        self.send_port = send_port
        self.recv_port = recv_port

        # Which local address to talk to the console from, or None to let
        # the routing table choose. Only matters on a machine with more
        # than one network card, where the console is reachable down one
        # of them and the route is ambiguous or simply wrong.
        self.bind_ip = bind_ip or None

        # Every connection to the console - one, or two when Settings >
        # DiGiCo has a second - and how they share the traffic.
        # second_link is (ip, send_port, recv_port, bind_ip).
        self.links = [MixerLink("Connection 1", mixer_ip, send_port,
                                recv_port, bind_ip)]
        if second_link is not None:
            self.links.append(MixerLink("Connection 2", *second_link))
        self.link_mode = link_mode if link_mode in LINK_MODES \
            else LINK_FAILOVER
        # For _is_duplicate: datagram -> (link index, arrived at).
        self._recent_datagrams = {}
        self._recent_pruned_at = 0.0

        self.command_queue = command_queue
        self.message_queue = message_queue

        self.running = True
        self.send_sock = None
        self.recv_sock = None

        self.cache = {}
        # The aux the sound tech has open on the surface right now, or
        # None. Only one aux can be on the faders at a time, so opening
        # one replaces the last. Not known until the console says - it
        # only says when it changes. RemoteServer shows it on the phones.
        self.tech_editing_aux = None
        self.banks = {}
        # The console's fader layout as the surface shows it: every bank
        # on every layer, keyed (layer, position), each {"name", "layer",
        # "position", "channels"} - see _store_bank. self.banks above is
        # the older name-keyed view, which loses the layer and drops a
        # bank with no input channels on it.
        self.bank_layout = {}
        self.loaded = False

        # Resync - see request_resync. Cache keys whose values predate
        # the resync, so the boot sequence asks for them again, and
        # whether it is running. The cache itself is left full: the
        # phones and the panels go on reading it throughout, and an
        # emptied one would leave them nothing to read.
        self._resync_requested = False
        self.resyncing = False
        self._stale = set()
        # Bumped as each resync begins, so a phone whose push loop slept
        # through a short one still learns it happened - see
        # RemoteServer._follow_resync.
        self.resync_epoch = 0

        self.snapshot_name = None
        self._snapshot_name_requested = False
        self.snapshot_names = {}

        # Bumped every time the console moves to a different snapshot.
        # A recall rewrites levels, pans and mutes across the whole desk
        # at once, and the console does not broadcast the thousands of
        # individual parameter changes that implies - so cached values
        # are stale from that moment until something asks again. Both the
        # desktop panel and each connected phone watch this and re-query
        # what they are actually showing; a plain counter rather than a
        # queued message because there is more than one such watcher and
        # they live on different threads.
        self.snapshot_epoch = 0

        self._last_received_at = None
        self._last_heartbeat_sent_at = 0.0

        # (address, sent_at) for the one outstanding boot query, so a
        # reply that arrives while it is still in flight does not cause
        # it to be asked for a second time. See request_next_parameter().
        self._pending_request = (None, 0.0)

        # What loading is currently waiting on, as a phrase to show the
        # operator ("Channels 12/72"). Read from the UI thread every
        # frame rather than pushed through message_queue: the stage
        # changes on nearly every reply, and that queue is drained at
        # 100ms and logs every entry it carries.
        self.loading_stage = None

        # Who wants meters, by source name -> channels. The console has a
        # single global slot table, so every surface that wants metering
        # has to share it: the desktop panel registers its visible bank,
        # each connected phone registers its own, and the subscription
        # sent to the console is the union. Without this a phone on a
        # different bank than the desktop would meter nothing at all.
        self._meter_sources = {}

        # Meter addresses the DiGiCo app has asked for, verbatim, when
        # the bridge is serving its meters instead of letting it
        # subscribe for itself - see DigicoAppBridge and set_app_meters.
        # Kept apart from _meter_sources because the app subscribes by
        # raw meter address and can ask for things no CLMix surface
        # draws: a gate meter, an EQ gain-reduction meter, an aux output.
        self._meter_app_addresses = []

        # DiGiCo App mode: CLMix is only a bridge for the official app
        # (see services/digico_bridge.py) and sends the console nothing
        # of its own beyond the heartbeat that keeps this connection
        # honest. Everything else CLMix queues is dropped in
        # _drain_commands, which is what makes the desktop and phones
        # unable to move anything whatever state their screens are in.
        #
        # Meters especially: the console's slot table is global and
        # /Meters/values names slots, not channels, so CLMix and the app
        # cannot both meter at once. While this is set the app has the
        # table to itself and anything on /Meters/values is its, meaning
        # nothing here. Surfaces still register what they want, so
        # leaving the mode picks up exactly where the screen is.
        self.bridge_only = False

        # The DigicoAppBridge relaying this connection, when capture is
        # on; handed every datagram sent and received. See
        # services/digico_bridge.py.
        self.bridge = None

        # The CompanionBridge, when the Bitfocus Companion switch is on;
        # handed every datagram the console sends. See
        # services/companion_bridge.py.
        self.companion = None

        # Called with (address, args, type_tags) for every message the
        # console sends bar /Meters/values, whether CLMix keeps it or not
        # - how a Show Backup reads whole strips, which arrive as bursts
        # of hundreds of addresses nothing else here caches. Runs on this
        # thread, so it must only collect. Returning True means the sink
        # has recorded the message itself and it is left out of the debug
        # log: a full backup is hundreds of thousands of strip replies,
        # every one of which lands in the backup's own files anyway. See
        # services/show_backup.py.
        self.message_sink = None

        # ALT route tracking - see INPUT_TYPE_PATTERN. The private two
        # are only touched on the worker thread (send_osc runs there too);
        # alt_routed, channel numbers as strings, is read by the remote
        # server.
        self.alt_routed = set()
        self._burst_at = {}
        self._queries_pending = {}
        self._input_type = {}
        self._alt_in = {}
        self._switched_at = {}

        # slot number -> (channel index, leg), mirroring whatever the UI
        # last subscribed via subscribe_meters(). /Meters/values reports
        # slots, not addresses, so this is the only way back to a channel.
        # A stereo channel occupies two slots, one per leg.
        self.meter_slots = {}
        # slot number -> the meter address bound to it, for every slot,
        # including ones only the DiGiCo app asked for. meter_slots holds
        # the subset CLMix itself draws; this is what the bridge needs to
        # turn the console's slot numbers back into addresses.
        self.meter_addresses = {}
        # (channel index, leg) -> (peak_db, rms_db); None means no signal.
        self.meter_levels = {}
        # (channel index, leg) -> how many samples have landed for it. The
        # console only sends a slot when its value changed, so a bump here
        # is the only way the UI can tell "a fresh sample arrived" from
        # "nothing was sent because the level is unchanged" - which the
        # meter's release ballistics depend on (see
        # MainWindow.refresh_meters).
        self.meter_seq = {}

        # Meter traffic counted while meter capture is off - see
        # METER_LOG_INTERVAL_SECONDS and CaptureSettings. Untouched
        # while capture is on, when every packet is logged instead.
        self._meter_packets = 0
        self._meter_pairs = 0
        self._meter_unmapped = 0
        self._meter_window_started_at = 0.0

    def run(self):
        try:
            log("info", f"Connecting to {self.mixer_ip}:{self.send_port} "
                f"(recv on port {self.recv_port})")
            self.message_queue.put(("status", "Connecting"))

            # Connection 1 failing to open fails the attempt, as it
            # always has. A second one that will not open is reported
            # and left out: the console is still reachable down the
            # first.
            self._open_link(self.links[0])
            self.send_sock = self.links[0].send_sock
            self.recv_sock = self.links[0].recv_sock

            for link in self.links[1:]:
                try:
                    self._open_link(link)
                except OSError as ex:
                    self._close_link(link)
                    link.failed = str(ex)
                    link.up = False
                    log("error", f"{link.name} to {link.ip}:{link.send_port} "
                        f"could not open: {ex}")

            if len(self.links) > 1:
                log("info", f"Connection mode: {LINK_MODES[self.link_mode]}")

            self.message_queue.put(("status", "Connected"))
            log("info", "Connected to mixer, loading parameters...")

            self._last_received_at = time.monotonic()
            for link in self.links:
                link.last_received_at = self._last_received_at

            # Start the heartbeat clock here rather than leaving it at 0,
            # which made the very first loop iteration fire one - its
            # reply then landed in the middle of loading as a message the
            # boot sequence had not asked for, and (before the in-flight
            # check in request_next_parameter) that alone was enough to
            # start duplicating every remaining query. Nothing needs a
            # liveness probe during load anyway: the replies are the
            # liveness.
            self._last_heartbeat_sent_at = time.monotonic()
            for link in self.links:
                link.last_heartbeat_sent_at = self._last_heartbeat_sent_at

            self.request_next_parameter()

            while self.running:
                if self._resync_requested:
                    self._begin_resync()

                self.receive_osc()
                self._flush_meter_log()
                self._check_heartbeat()
                self._drain_commands()

                # Loading is otherwise driven entirely by inbound replies,
                # so a request that never arrives (or whose reply does
                # not) would stall it with nothing left to restart it.
                # The in-flight check makes this a no-op until the
                # outstanding query has actually timed out.
                if not self.loaded or self.resyncing:
                    self.request_next_parameter()

        except Exception as ex:
            log("error", f"Worker error: {ex!r}")
            self.message_queue.put(("status", f"Error: {ex}"))

        finally:
            for link in self.links:
                self._close_link(link)

            log("info", "Disconnected from mixer")
            self.message_queue.put(("status", "Disconnected"))

    def _open_link(self, link):
        """Opens one connection's two sockets. Raises OSError if either
        will not open (a port in use, an adapter gone)."""
        link.send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            link.send_sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_SNDBUF, self.SEND_BUFFER_BYTES
            )
        except OSError as ex:
            log("warning", f"Could not enlarge the send buffer: {ex}")

        if link.bind_ip:
            # Port 0 - the source port does not matter, only which
            # card the packets leave by. Without this the routing
            # table picks, which on a two-card machine may not be the
            # card the console is on.
            link.send_sock.bind((link.bind_ip, 0))

        log("debug", f"{link.name}: send socket created "
            f"(from {link.bind_ip or 'any'}) to {link.ip}:{link.send_port}")

        link.recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            link.recv_sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_RCVBUF, self.RECV_BUFFER_BYTES
            )
        except OSError as ex:
            log("warning", f"Could not enlarge the receive buffer: {ex}")
        link.recv_sock.bind((link.bind_ip or "", link.recv_port))
        link.recv_sock.settimeout(0.1)
        log("debug", f"{link.name}: recv socket bound on "
            f"{link.bind_ip or 'all adapters'}:{link.recv_port}")

    @staticmethod
    def _close_link(link):
        for sock in (link.send_sock, link.recv_sock):
            if sock is not None:
                sock.close()
        link.send_sock = None
        link.recv_sock = None

    def link_status(self):
        """[(name, state)] for every connection, state one of "active"
        (carrying traffic), "standby" (answering, held in reserve),
        "down" (not answering) or "failed: <why>" (would not open). Read
        from the UI thread."""
        status = []
        carrying = self._route_candidates()

        for link in self.links:
            if link.failed:
                state = f"failed: {link.failed}"
            elif not link.up:
                state = "down"
            elif self.link_mode == LINK_BALANCED or \
                    (carrying and carrying[0] is link):
                state = "active"
            else:
                state = "standby"
            status.append((link.name, state))

        return status

    def _route_candidates(self):
        return [link for link in self.links if link.open and link.up]

    def _route(self, address):
        """The connection a message goes down - see LINK_FAILOVER and
        LINK_BALANCED. Connection 1 when none is answering, so the
        heartbeat still goes out and can notice it come back."""
        usable = self._route_candidates()

        if not usable:
            return self.links[0]

        if self.link_mode == LINK_BALANCED and len(usable) > 1:
            # By address, not in turn: two writes to one fader taking
            # different routes could arrive in the wrong order and leave
            # it at the older value.
            return usable[zlib.crc32(address.encode()) % len(usable)]

        return usable[0]

    def _is_duplicate(self, data, index, now):
        """Whether this datagram is the console's copy, on another
        connection, of one just handled - the console sends a change to
        every device it has, so with two connections most things arrive
        twice."""
        if len(self.links) < 2:
            return False

        recent = self._recent_datagrams

        if now - self._recent_pruned_at > 1.0 or \
                len(recent) > self.DUPLICATE_MEMORY:
            self._recent_pruned_at = now
            cutoff = now - self.DUPLICATE_WINDOW_SECONDS
            for key in [k for k, (_, at) in recent.items() if at < cutoff]:
                del recent[key]

        seen = recent.get(data)

        if seen is not None and seen[0] != index and \
                now - seen[1] <= self.DUPLICATE_WINDOW_SECONDS:
            # Forgotten once matched, so a genuine repeat that follows
            # is not taken for a copy.
            del recent[data]
            return True

        recent[data] = (index, now)
        return False

    def receive_osc(self):
        socks = [link.recv_sock for link in self.links if link.recv_sock]

        # The command queue's wake socket rides along, so a queued
        # command ends the wait at once - see WakingQueue.
        wake_socket = getattr(self.command_queue, "wake_socket", None)
        wake = wake_socket() if wake_socket is not None else None

        if len(socks) == 1 and wake is None:
            readable = socks
        else:
            try:
                readable, _, _ = select.select(
                    socks + ([wake] if wake is not None else []), [], [], 0.1
                )
            except (OSError, ValueError):
                return

        for sock in readable:
            if sock is wake:
                self.command_queue.clear_wake()
                continue

            try:
                data, sender = sock.recvfrom(65535)
            except socket.timeout:
                continue

            self._receive_datagram(sock, data, sender)

    def _receive_datagram(self, sock, data, sender):
        now = time.monotonic()
        index = next(i for i, link in enumerate(self.links)
                     if link.recv_sock is sock)
        self.links[index].last_received_at = now
        self._last_received_at = now

        if self._is_duplicate(data, index, now):
            return

        # Relayed before CLMix reads it, so the app is never kept
        # waiting on this side's own handling.
        bridge = self.bridge
        if bridge is not None:
            bridge.from_console(data, sender)

        companion = self.companion
        if companion is not None:
            companion.from_console(data)

        self._handle_datagram(data, sender)

    def _handle_datagram(self, data, sender, depth=0):
        """Log one inbound datagram, then act on whatever it carries.

        Everything that lands on the receive socket comes through here
        and reaches the debug log whether or not this app has any use
        for it: every message, every message nested inside a bundle, and
        the bytes of anything that decodes as neither. The only traffic
        that can be turned down is metering, and only to a count (see
        CaptureSettings) - nothing is ever dropped unrecorded.
        """
        if depth > self.MAX_BUNDLE_DEPTH:
            self._log_received(
                sender,
                f"bundle nested past {self.MAX_BUNDLE_DEPTH} levels, "
                f"{len(data)} bytes left unread",
                depth
            )
            return

        if OscBundle.dgram_is_bundle(data):
            try:
                bundle = OscBundle(data)
            except (BundleParseError, ParseError):
                self._log_unparsed(data, sender, depth)
                return

            self._log_received(
                sender,
                f"#bundle timestamp {bundle.timestamp} "
                f"({bundle.num_contents} elements, {len(data)} bytes)",
                depth
            )

            for index in range(bundle.num_contents):
                self._handle_datagram(
                    bundle.content(index).dgram, sender, depth + 1
                )

            return

        try:
            message = OscMessage(data)
        except (ParseError, UnicodeDecodeError):
            # A truncated datagram, or traffic from something else that
            # found this port. Dropping these silently (which is what
            # this used to do) made "the console is sending nothing" and
            # "the console is sending something we cannot read" look
            # identical in the log, so they get reported as bytes.
            #
            # UnicodeDecodeError should now be unreachable - osc_text
            # makes string parsing tolerant - but it is caught here as
            # well because the cost of missing one is the whole console
            # connection, not one datagram.
            self._log_unparsed(data, sender, depth)
            return

        self._dispatch_message(
            message.address, list(message.params), data, sender, depth
        )

    def _dispatch_message(self, address, args, data, sender, depth=0):
        analyzer.record(IN, address, args, self._type_tags(data), data)

        # Meters are stored here rather than pushed through
        # message_queue as state, but they are logged like any other
        # message unless the Logs window has turned that down - at which
        # point they are counted instead, never simply discarded.
        if address == "/Meters/values":
            self._handle_meter_values(args)

            if capture.meters:
                self._log_received(
                    sender, self._describe(address, args, data), depth
                )
            else:
                self._count_meter_packet(args)

            return

        self._stale.discard(address)

        sink = self.message_sink
        recorded = sink is not None and sink(address, args, self._type_tags(data))

        snapshot_changed = SNAPSHOT_CHANGED_PATTERN.match(address)

        if address == "/Layout/Layout/Banks":
            self._store_bank(args)
        elif address == "/Snapshots/Current_Snapshot":
            self._handle_current_snapshot(args)
        elif snapshot_changed:
            self._handle_current_snapshot([int(snapshot_changed.group(1))])
        elif address == "/Snapshots/name":
            self._handle_snapshot_name(args)
        elif RENAME_SNAPSHOT_PATTERN.match(address):
            self._handle_snapshot_renamed(address, args)
        elif SENDS_TO_FADERS_PATTERN.match(address):
            self._handle_sends_to_faders(address, args)
        elif any(pattern.match(address) for pattern in CACHEABLE_ADDRESSES):
            self.cache[address] = args

        # Not while a backup is reading the desk: it asks for input_type
        # and the alt values on every channel, which is no news about any
        # of them.
        if self.loaded and sink is None:
            self._track_alt_route(address, args)

        if not recorded:
            self._log_received(sender, self._describe(address, args, data), depth)

        if not self.loaded or self.resyncing:
            self.request_next_parameter()

    def _handle_sends_to_faders(self, address, args):
        aux = int(SENDS_TO_FADERS_PATTERN.match(address).group(1))

        try:
            opened = bool(args) and float(args[0]) >= 0.5
        except (TypeError, ValueError):
            return

        if opened:
            self.tech_editing_aux = aux
        elif self.tech_editing_aux == aux:
            self.tech_editing_aux = None

    def _track_alt_route(self, address, args):
        """Whether a channel has an alt route, from its input bursts -
        see INPUT_TYPE_PATTERN."""
        head_amp = HEAD_AMP_PATTERN.match(address)
        if head_amp:
            count, asked_at = self._queries_pending.get(address, (0, 0.0))
            if count and time.monotonic() - asked_at <= QUERY_SECONDS:
                # The answer to our own question, not a patch.
                self._queries_pending[address] = (count - 1, asked_at)
            else:
                slot = "alt" if head_amp.group(2) else "main"
                self._burst_at[(head_amp.group(1), slot)] = time.monotonic()
            return

        alt_in = ALT_IN_PATTERN.match(address)
        if alt_in:
            channel = alt_in.group(1)
            try:
                value = float(args[0])
            except (IndexError, TypeError, ValueError):
                return
            previous = self._alt_in.get(channel)
            if previous is not None and previous != value:
                self._switched_at[channel] = time.monotonic()
            self._alt_in[channel] = value
            return

        input_changed = INPUT_TYPE_PATTERN.match(address)
        if not input_changed:
            return

        channel = input_changed.group(1)
        now = time.monotonic()
        alt_at = self._burst_at.pop((channel, "alt"), None)
        main_at = self._burst_at.pop((channel, "main"), None)
        try:
            input_type = float(args[0])
        except (IndexError, TypeError, ValueError):
            input_type = None
        previous = self._input_type.get(channel)
        self._input_type[channel] = input_type

        if alt_at is not None and now - alt_at <= BURST_SECONDS:
            self.alt_routed.add(channel)
        elif main_at is not None and now - main_at <= BURST_SECONDS or \
                input_type == 0.0 and previous != 0.0:
            # The main route coming or going, which says nothing about
            # the alt.
            pass
        elif now - self._switched_at.get(channel, -BURST_SECONDS - 1) \
                <= BURST_SECONDS or self._alt_in.get(channel) == 1.0:
            # Main/ALT switched, not the route removed. The echo of
            # main/alt_in can land either side of input_type, hence both.
            pass
        else:
            self.alt_routed.discard(channel)

        self._request_input_state(channel)

    def _request_input_state(self, channel):
        """Re-read a channel's input after the console reported input_type
        for it - see INPUT_TYPE_PATTERN."""
        for leaf in INPUT_STATE_LEAVES:
            self.send_osc(
                f"/Input_Channels/{channel}/Channel_Input/{leaf}/?", []
            )

    def _describe(self, address, args, data):
        """One message written out in full: what it says it is, what it
        decoded to, and the bytes it arrived as.

        The type tags and the raw bytes are there because the decoded
        form alone hides the things worth knowing about an undocumented
        parameter - an int that arrives as a float, a flag that is
        really an enum, a trailing argument pythonosc drops - and this
        log is what the protocol notes get written from.
        """
        return (
            f"{address} {self._type_tags(data)} {args} | "
            f"{len(data)} bytes | {self._hex_preview(data)}"
        )

    @staticmethod
    def _type_tags(data):
        """The console's own type tag string for a message, e.g. ",iiis".

        Read back off the wire rather than inferred from the decoded
        arguments, so it says what the console claimed to send even when
        that is not what came out the other side. "," is a message with
        no arguments at all; "?" is one whose tags could not be read.
        """
        try:
            _address, index = osc_types.get_string(data, 0)

            if not data[index:]:
                return ","

            tags, _index = osc_types.get_string(data, index)
        except osc_types.ParseError:
            return "?"

        return tags

    def _hex_preview(self, data):
        preview = data[:self.RAW_PREVIEW_BYTES]
        truncated = "..." if len(data) > self.RAW_PREVIEW_BYTES else ""

        return f"{preview.hex(' ')}{truncated}"

    def _log_received(self, sender, text, depth=0):
        """One inbound line for the debug log.

        Logged here on the worker rather than handed to the UI's message
        pump, as it used to be: during a load or resync that was thousands
        of lines queued for the Tk thread to log, and their timestamps
        were when the UI got round to them rather than when they landed.

        depth indents a bundle's contents under the bundle header so a
        grouped update reads as one thing rather than as a run of
        unrelated messages that happen to share a timestamp.
        """
        log("debug",
            f"Received from {sender[0]}:{sender[1]}: {'  ' * depth}{text}")

    def _log_unparsed(self, data, sender, depth=0):
        """Report a datagram no decoder accepted, rather than dropping it."""
        analyzer.record(IN, "(undecodable datagram)", data=data)

        preview = data[:self.RAW_PREVIEW_BYTES]
        printable = "".join(
            chr(byte) if 32 <= byte < 127 else "." for byte in preview
        )
        truncated = "..." if len(data) > self.RAW_PREVIEW_BYTES else ""

        self._log_received(
            sender,
            f"undecodable datagram, {len(data)} bytes | "
            f"{printable}{truncated} | {self._hex_preview(data)}",
            depth
        )

    def _count_meter_packet(self, args):
        """Tally one /Meters/values packet for the periodic summary line."""
        if not self._meter_packets:
            # Start of a fresh reporting window. Timed from the first
            # packet in it rather than from the last summary, so a
            # summary that follows a quiet spell reports the length of
            # the burst and not the length of the silence.
            self._meter_window_started_at = time.monotonic()

        self._meter_packets += 1

        for i in range(0, len(args) - 1, 2):
            self._meter_pairs += 1

            if int(args[i]) not in self.meter_slots:
                self._meter_unmapped += 1

    def _flush_meter_log(self):
        """Report meters counted while meter capture was off.

        A no-op with capture on, where the counters stay empty because
        every packet is logged as it lands. Driven from the run loop
        rather than from the packets themselves so the last burst before
        metering stops is still reported instead of sitting in the
        counters until the next packet arrives.
        """
        if not self._meter_packets:
            return

        elapsed = time.monotonic() - self._meter_window_started_at

        # Capture coming back on closes the window early, so packets
        # counted while it was off are reported then rather than waiting
        # out an interval that no longer applies.
        if not capture.meters and elapsed < self.METER_LOG_INTERVAL_SECONDS:
            return

        unmapped = (
            f", {self._meter_unmapped} for unsubscribed slots"
            if self._meter_unmapped else ""
        )
        log("debug",
            f"Received: /Meters/values x{self._meter_packets} "
            f"({self._meter_pairs} slot values{unmapped}) in {elapsed:.1f}s "
            f"across {len(self.meter_slots)} subscribed slots")

        self._meter_packets = 0
        self._meter_pairs = 0
        self._meter_unmapped = 0

    def _check_heartbeat(self):
        """Each connection is polled and timed on its own. The session
        only ends when none is answering; one that stops while another
        still does is logged, and its traffic moves to the other."""
        now = time.monotonic()
        answering = False

        for link in self.links:
            if not link.open:
                continue

            alive = now - link.last_received_at <= self.HEARTBEAT_TIMEOUT_SECONDS

            if alive != link.up:
                link.up = alive
                if len(self.links) > 1:
                    log("warning" if not alive else "info",
                        f"{link.name} ({link.ip}) "
                        + ("stopped answering" if not alive else "is back"))

            answering = answering or alive

            if now - link.last_heartbeat_sent_at > self.HEARTBEAT_INTERVAL_SECONDS:
                link.last_heartbeat_sent_at = now
                self._last_heartbeat_sent_at = now
                self.send_osc("/Snapshots/Current_Snapshot/?", [], link=link)

        if not answering:
            log("error", f"No response from mixer for "
                f"{self.HEARTBEAT_TIMEOUT_SECONDS:.0f}s - connection lost")
            self.running = False

    def _handle_current_snapshot(self, args):
        changed = self.cache.get("/Snapshots/Current_Snapshot") != args
        self.cache["/Snapshots/Current_Snapshot"] = args

        if changed:
            self.snapshot_epoch += 1
            self.snapshot_name = None
            self._snapshot_name_requested = False
            self._request_snapshot_name()

    def _handle_snapshot_name(self, args):
        if not args:
            return

        # The console broadcasts one of these per snapshot in response to
        # a single "/Snapshots/names/?" query, so this also builds up the
        # full index -> name catalog used for name-based access control.
        self.snapshot_names[int(args[0])] = args[-1]

        current = self.cache.get("/Snapshots/Current_Snapshot")

        if current is None or args[0] != current[0]:
            return

        self.snapshot_name = args[-1]
        self.message_queue.put(("snapshot", (current[0], self.snapshot_name)))

    def _handle_snapshot_renamed(self, address, args):
        match = RENAME_SNAPSHOT_PATTERN.match(address)

        if not args:
            return

        self.snapshot_names[int(match.group(1))] = args[0]

        current = self.cache.get("/Snapshots/Current_Snapshot")

        if current is None or int(match.group(1)) != current[0]:
            return

        self.snapshot_name = args[0]
        self.message_queue.put(("snapshot", (current[0], self.snapshot_name)))

    def _request_snapshot_name(self):
        if self.bridge_only and self.loaded:
            # Not asked for in DiGiCo App mode - the catalog loading built
            # usually already knows it. If not, apply_capture_mode asks
            # on the way out.
            # Only once loaded: loading itself waits on this name, and it
            # all happens before the bridge opens, so none of it can land
            # in the middle of the app's session.
            current = self.cache.get("/Snapshots/Current_Snapshot")
            name = self.snapshot_names.get(int(current[0])) if current else None

            if name is not None:
                self.snapshot_name = name
                self.message_queue.put(("snapshot", (current[0], name)))

            return

        if not self._snapshot_name_requested:
            self.send_osc("/Snapshots/names/?", [])
            self._snapshot_name_requested = True

    def _store_bank(self, args):
        if len(args) < 6:
            return

        name = args[0]
        channels = []
        # Every strip on the bank's faders, in order, as (kind, number) -
        # inputs and DCAs, groups, auxes, matrices and multis alike.
        strips = []
        # The same, by fader: one entry per fader in order, None where the
        # fader is empty ("", 0) or holds nothing Mixer Control shows - so
        # the gaps an operator leaves between groups of strips survive.
        slots = []

        for i in range(4, len(args) - 1, 2):
            kind = args[i]
            index = args[i + 1]
            slot = None

            if kind == "Input_Channels":
                channels.append(int(index))
            if kind in LAYOUT_STRIP_KINDS:
                try:
                    slot = (kind, int(index))
                    strips.append(slot)
                except (TypeError, ValueError):
                    slot = None
            slots.append(slot)

        if channels:
            self.banks[name] = channels

        self._store_layout_bank(args, channels, strips, slots)

    def _store_layout_bank(self, args, channels, strips=(), slots=()):
        """File one reply into bank_layout, by layer and position.

        The console answers once per side, and the L and R halves of a
        bank carry the same name. Each side's inputs are kept apart and
        merged, the left's first, so a side holding strips the other does
        not still counts - and a later reply for one side replaces just
        that side, so a strip taken off the desk does not linger. Kept
        even with no inputs at all: a DCA or output bank is still a bank
        on the surface, and the phone lists every one.

        "slots" is the bank fader by fader, None for an empty one, so a
        phone can put each strip where the desk has it. The two sides are
        laid over each other position by position, the left's strip
        winning where both hold one (in every capture they held the same).
        """
        try:
            layer = int(args[2])
            position = int(args[3])
        except (TypeError, ValueError):
            return

        key = (layer, position)
        entry = self.bank_layout.get(key)

        if entry is None or entry["name"] != args[0]:
            entry = {"name": args[0], "layer": layer, "position": position,
                     "sides": {}, "channels": [], "strip_sides": {},
                     "strips": [], "slot_sides": {}, "slots": []}
            self.bank_layout[key] = entry

        entry["sides"][str(args[1])] = list(channels)
        entry.setdefault("strip_sides", {})[str(args[1])] = list(strips)

        # Every strip, the same way the inputs are merged below.
        merged_strips = []
        for side in sorted(entry["strip_sides"]):
            for strip in entry["strip_sides"][side]:
                if strip not in merged_strips:
                    merged_strips.append(strip)
        entry["strips"] = merged_strips

        entry.setdefault("slot_sides", {})[str(args[1])] = list(slots)
        sides = [entry["slot_sides"][side] for side in sorted(entry["slot_sides"])]
        width = max((len(side) for side in sides), default=0)
        entry["slots"] = [
            next((side[i] for side in sides if i < len(side) and side[i]), None)
            for i in range(width)
        ]

        merged = []
        for side in sorted(entry["sides"]):
            for channel in entry["sides"][side]:
                if channel not in merged:
                    merged.append(channel)
        entry["channels"] = merged

    def request_resync(self):
        """Pull the console's layout, names and snapshot again without
        dropping the connection. Any thread; the worker picks it up on
        its next pass. Phones stay connected throughout."""
        self._resync_requested = True

    def _begin_resync(self):
        """Run the boot sequence again over the connection that is up.

        Everything loading asked for is marked stale rather than removed,
        so it is asked again while readers keep the old values until the
        new ones land.
        """
        self._resync_requested = False

        if not self.loaded or self.resyncing:
            return

        log("info", "Resyncing with the mixer")

        self._stale = set(self.cache)
        self.resyncing = True
        self.resync_epoch += 1
        self._pending_request = (None, 0.0)

        # Asked again, but the name in hand is kept until the answer
        # lands: a phone on a snapshot-scoped account cannot act while
        # it is None (RemoteServer._snapshot_allowed), and a resync is
        # no reason to lock it out.
        self._snapshot_name_requested = False
        self._request_snapshot_name()

        self.message_queue.put(("status", "Resyncing"))
        self.request_next_parameter()

    def _missing(self, address):
        """Whether the boot sequence still has to ask for address -
        never received, or received before a resync began."""
        return address not in self.cache or address in self._stale

    def _next_boot_query(self):
        """(query, stage) for the next boot parameter still missing.

        (None, None) once everything below is cached. Pure lookup - it
        decides what to ask for without asking, so
        request_next_parameter() can compare it against what is already
        in flight before sending anything. The stage travels with the
        query because the counts that make it useful ("Channels 12/72")
        are only known here.
        """
        if self._missing("/Console/Input_Channels"):
            return "/Console/Channels/?", "Console"

        if self._missing("/Console/Aux_Outputs/modes"):
            return "/Console/Aux_Outputs/modes/?", "Aux layout"

        # Needed before the first meter subscription, since it decides how
        # many slots each channel takes - see subscribe_meters(). The
        # group list does the same for a group on a Mixer Control bank,
        # the master among them.
        if self._missing("/Console/Input_Channels/modes"):
            return "/Console/Input_Channels/modes/?", "Channel layout"

        if self._missing("/Console/Group_Outputs/modes"):
            return "/Console/Group_Outputs/modes/?", "Group layout"

        aux_modes = self.cache["/Console/Aux_Outputs/modes"]
        total = len(aux_modes)
        for i in range(1, total + 1):
            address = f"/Aux_Outputs/{i}/Buss_Trim/name"
            if self._missing(address):
                return f"{address}/?", f"Auxes {i}/{total}"

        channel_count = int(self.cache["/Console/Input_Channels"][0])
        for i in range(1, channel_count + 1):
            address = f"/Input_Channels/{i}/Channel_Input/name"
            if self._missing(address):
                return f"{address}/?", f"Channels {i}/{channel_count}"

        if self._missing("/Snapshots/Current_Snapshot"):
            return "/Snapshots/Current_Snapshot/?", "Snapshots"

        return None, None

    def request_next_parameter(self):
        query, stage = self._next_boot_query()
        self.loading_stage = stage

        if query is None:
            if self.snapshot_name is None:
                # Self-guarding on _snapshot_name_requested, so unlike the
                # address queries above it never needed in-flight tracking.
                self.loading_stage = "Snapshot names"
                self._request_snapshot_name()
                return

            # Named rather than cleared: "Loaded" reaches the UI through
            # message_queue, which is drained at 100ms, and a stage of
            # None in that gap renders as a bare "Loading". The layout
            # query below is genuinely what is outstanding there.
            self.loading_stage = "Layout"
            self.loaded = True

            if self.resyncing:
                self.resyncing = False
                self._stale.clear()
                # Rebuilt from the answer to the query below, so a bank
                # deleted on the desk does not linger.
                self.banks = {}
                self.bank_layout = {}
                # Everything else in the cache - levels, pans, mutes, EQ
                # - is re-read by whoever shows it, the same way as after
                # a snapshot recall.
                self.snapshot_epoch += 1
                log("info", "Mixer resynced")
            else:
                log("info", "Mixer fully loaded and ready")

            self.message_queue.put(("status", "Loaded"))
            self.send_osc("/Layout/Layout/Banks/?", [])
            return

        # Ask once, then wait for the answer. This runs on every inbound
        # message during load, and without the check below it re-sent
        # whatever was still uncached each time - so any message beyond
        # the one reply being waited for (the console's nine-message
        # topology burst, a heartbeat reply, an unsolicited broadcast)
        # duplicated every remaining boot query, permanently.
        now = time.monotonic()
        pending, sent_at = self._pending_request

        if query == pending and now - sent_at < self.BOOT_RETRY_SECONDS:
            return

        self._pending_request = (query, now)
        self.send_osc(query, [])

    @classmethod
    def decode_meter(cls, value):
        """Unpack one /Meters/values int into (peak_db, rms_db).

        Either field may be None, meaning no signal - the console sends
        the floor field (126) as a sentinel rather than as a measurement.
        """
        value = int(value)
        peak = (value >> 16) & 0xFF
        rms = value & 0xFF

        return (
            None if peak >= cls.METER_FLOOR_FIELD else float(-peak),
            None if rms >= cls.METER_FLOOR_FIELD else float(-rms),
        )

    def _handle_meter_values(self, args):
        if self.bridge_only:
            # Not ours: in the passive mode the app owns the slot table,
            # so these slot numbers mean its channels, not the ones in
            # meter_slots. Otherwise the table is CLMix's, whether or not
            # it is also feeding the app from it.
            return

        # Flat [slot, value, slot, value, ...] pairs, carrying only the
        # slots that actually changed - so the length varies per packet
        # and slot n is NOT at index 2n. Always walk it as pairs.
        for i in range(0, len(args) - 1, 2):
            key = self.meter_slots.get(int(args[i]))

            if key is not None:
                self.meter_levels[key] = self.decode_meter(args[i + 1])
                self.meter_seq[key] = self.meter_seq.get(key, 0) + 1

    def channel_is_stereo(self, channel):
        """Whether channel is a stereo pair, per /Console/Input_Channels/modes.

        channel may also be a Mixer Control strip id (services/strips.py):
        a group or aux reads its own modes list, and a strip whose kind
        has none - a matrix, a DCA, a multi - is mono.

        Falls back to mono when the modes list is missing or too short:
        metering one leg of a stereo channel under-reads, while metering
        a mono channel's absent right leg would show a dead bar, so mono
        is the safer guess with incomplete information.
        """
        strip = strip_of(channel)
        if strip is not None:
            kind, number = strip
            info = STRIP_KINDS[kind]
            if info.modes_address is None:
                return False
            return self._mode_is_stereo(info.modes_address, number, info.modes_max)

        return self._mode_is_stereo("/Console/Input_Channels/modes", channel)

    def aux_is_stereo(self, aux):
        """Whether aux bus is stereo, per /Console/Aux_Outputs/modes.

        Falls back to mono, i.e. no pan, when the modes list is missing
        or too short. Showing a pan control that silently does nothing is
        worse than omitting one that would have worked, and the list is
        fetched during boot so a missing entry means something is wrong
        rather than merely slow.
        """
        return self._mode_is_stereo("/Console/Aux_Outputs/modes", aux)

    def _mode_is_stereo(self, address, index, modes_max=2):
        modes = self.cache.get(address, [])

        if not 1 <= index <= len(modes):
            return False

        return is_stereo_mode(modes[index - 1], modes_max)

    def channel_legs(self, channel):
        """The meter legs to subscribe and draw for channel - none at all
        for a strip with no meter of its own, a DCA or a multi."""
        strip = strip_of(channel)
        if strip is not None and STRIP_KINDS[strip[0]].meter_address is None:
            return ()
        return self.METER_LEGS_STEREO if self.channel_is_stereo(channel) \
            else self.METER_LEGS_MONO

    def subscribe_meters(self, channels, source="desktop"):
        """Register one surface's channels and re-bind the console's slots.

        One slot per leg: mono channels take a single slot, stereo
        channels two. Slot numbers are ours to assign and are handed back
        verbatim in /Meters/values, so nothing but this mapping needs to
        know that a strip's two bars are adjacent slots.

        Safe to call from any thread: the actual sends go out through
        command_queue on the worker thread. Only register what is on
        screen - this is a continuous ~30Hz stream, not a poll.
        """
        channels = list(channels)

        if self._meter_sources.get(source) == channels:
            # Re-registering the same set would otherwise clear and
            # rebuild the console's whole slot table for nothing, which
            # blanks every other surface's meters for a moment.
            return

        self._meter_sources[source] = channels
        self._rebuild_meter_subscription()

    def release_meters(self, source):
        """Drop a surface's claim - a phone disconnecting, say."""
        if self._meter_sources.pop(source, None) is not None:
            self._rebuild_meter_subscription()

    def set_app_meters(self, addresses):
        """What the DiGiCo app wants metered, as raw meter addresses.

        Called by the bridge when it is answering the app's meter
        subscription itself rather than passing it to the console. Any
        thread. Rebuilds only on a real change, because the app re-sends
        its whole subscription about once a second (PROTOCOL.md,
        "Subscribing") and rebinding the console's table that often
        would blank everyone's meters once a second.
        """
        addresses = list(addresses)

        if addresses == self._meter_app_addresses:
            return

        self._meter_app_addresses = addresses
        self._rebuild_meter_subscription()

    def _rebuild_meter_subscription(self):
        # Ordered union, by meter address. The desktop's own strips claim
        # slots first, then the DiGiCo app if the bridge is serving it -
        # it asked for named addresses and cannot degrade gracefully the
        # way a CLMix surface can - and phones last, so if the cap below
        # ever bites it is a phone that loses metering rather than an
        # operator at a surface.
        wanted = []
        display = {}

        def want(address, key=None):
            if address not in wanted:
                wanted.append(address)
            if key is not None:
                display.setdefault(address, key)

        for source in sorted(self._meter_sources, key=lambda s: s != "desktop"):
            if source == "desktop":
                for channel in self._meter_sources[source]:
                    for leg in self.channel_legs(channel):
                        want(self.channel_meter_address(channel, leg),
                             (channel, leg))

        for address in self._meter_app_addresses:
            want(address)

        for source in sorted(self._meter_sources):
            if source == "desktop":
                continue
            for channel in self._meter_sources[source]:
                for leg in self.channel_legs(channel):
                    want(self.channel_meter_address(channel, leg),
                         (channel, leg))

        self.meter_slots = {}
        self.meter_addresses = {}
        self.meter_levels = {}
        self.meter_seq = {}

        if self.bridge_only:
            return

        for address in wanted[:self.MAX_METER_SLOTS]:
            slot = len(self.meter_addresses)
            self.meter_addresses[slot] = address

            key = display.get(address)
            if key is not None:
                self.meter_slots[slot] = key

        self.command_queue.put("/Meters/clear")

        for slot, address in self.meter_addresses.items():
            self.command_queue.put(f"/Meters/request/{slot} {address}")

    @staticmethod
    def channel_meter_address(channel, leg):
        """An input's meter, or a group's, aux's or matrix's - see
        services/strips.py. Only asked for legs channel_legs gave, so a
        strip with no meter never reaches here."""
        strip = strip_of(channel)
        if strip is not None:
            kind, number = strip
            return STRIP_KINDS[kind].meter_address.format(n=number, leg=leg)
        return f"/Input_Channels/{channel}/Channel_Input/post_meter/{leg}"

    # What CLMix may still send in DiGiCo App mode, besides the heartbeat
    # (which _check_heartbeat sends directly, not through the queue).
    # Only the one clear that hands the meter table over on the way in.
    BRIDGE_ONLY_ALLOWED = frozenset({"/Meters/clear"})

    def apply_capture_mode(self, capturing, allow_control):
        """Put the worker into the state a capture needs. Any thread.

        The one place the three states are expressed, because the
        transitions between them are easy to get wrong:

          not capturing            CLMix drives the desk and owns the
                                   meter table, as normal.
          capturing, no control    DiGiCo App mode: the worker drops
                                   everything CLMix queues bar the one
                                   clear below, so the capture holds the
                                   app's traffic and nobody can move the
                                   desk underneath it.
          capturing, control       CLMix drives the desk as normal and
                                   keeps the meter table, subscribing to
                                   what the app wants as well as its own
                                   and feeding the app from it - see
                                   set_app_meters and DigicoAppBridge.

        Only the passive state gives the table up, and only on the way
        in, so the app inherits an empty one rather than CLMix's slots.
        """
        passive = capturing and not allow_control
        was_passive = self.bridge_only

        self.bridge_only = passive

        # Whatever the app had CLMix metering on its behalf goes with the
        # capture; leaving it would keep slots bound to addresses nothing
        # is drawing any more.
        dropped_app_meters = bool(self._meter_app_addresses) and not capturing
        if not capturing:
            self._meter_app_addresses = []

        if passive:
            if not was_passive:
                # Hand the table over, and blank the meters here -
                # desktop and phones - rather than leaving them frozen on
                # their last reading.
                self.meter_slots = {}
                self.meter_addresses = {}
                self.meter_levels = {}
                self.meter_seq = {}
                self.command_queue.put("/Meters/clear")
        elif was_passive or dropped_app_meters:
            self._rebuild_meter_subscription()

        if was_passive and not passive and self.snapshot_name is None:
            # Asked for on the way out of the passive mode, which is the
            # one state that suppresses it - see _request_snapshot_name.
            self._snapshot_name_requested = False
            self.command_queue.put("/Snapshots/names/?")

        if self.snapshot_name is None:
            self._snapshot_name_requested = False
            self.command_queue.put("/Snapshots/names/?")

    def send_osc(self, address, args, types=None, link=None):
        """Send one message. types, when given, is its OSC type tag
        string ("f", "s", "ff"...) - for a restore, which must write a
        value back exactly as the console reported it rather than as
        whatever python-osc would infer from the Python value. link sends
        it down that connection rather than the one _route picks - for
        each connection's own heartbeat."""
        log("debug", f"Sent: {address} {args}")

        # So their answers are not mistaken for an ALT burst - see
        # _track_alt_route.
        if address.endswith("/?") and HEAD_AMP_PATTERN.match(address[:-2]):
            key = address[:-2]
            count, _ = self._queries_pending.get(key, (0, 0.0))
            self._queries_pending[key] = (count + 1, time.monotonic())

        # A switch of our own (a phone's), so the burst it sets off is
        # not read as the route going - see _track_alt_route.
        switch = ALT_IN_PATTERN.match(address)
        if switch:
            self._switched_at[switch.group(1)] = time.monotonic()

        builder = OscMessageBuilder(address=address)

        for index, arg in enumerate(args):
            if types and index < len(types):
                builder.add_arg(arg, types[index])
            else:
                builder.add_arg(arg)

        dgram = builder.build().dgram

        if not self._sendto(dgram, address, link):
            return

        analyzer.record(OUT, address, args, self._type_tags(dgram), dgram)

        bridge = self.bridge
        if bridge is not None:
            bridge.from_clmix(dgram)

    def _sendto(self, dgram, address, link=None):
        """Put one datagram on the wire. False if it did not go.

        A failed send used to come out of run()'s try, which ended the
        worker thread and the connection with it - so one datagram the
        OS had no room for (Windows: WSAENOBUFS, seen part-way through
        a restore, which writes thousands of them) took the console
        down rather than costing a packet. UDP is allowed to lose this
        one anyway: a restore reads back what it wrote and writes the
        difference again, and anything else here is re-sent by the next
        move of the control that sent it.
        """
        link = link or self._route(address)

        if link.send_sock is None:
            return False

        for wait in self.SEND_RETRY_WAITS + (None,):
            try:
                link.send_sock.sendto(dgram, (link.ip, link.send_port))
                return True
            except OSError as ex:
                if wait is None or ex.errno not in self.SEND_RETRY_ERRNOS:
                    log("warning", f"Dropped {address}: {ex}")
                    return False

                time.sleep(wait)

        return False

    def _drain_commands(self):
        # Pulling only one queued command per loop iteration (the old
        # behavior) capped outgoing throughput at roughly one command per
        # receive_osc() timeout (~0.1s) whenever the console was quiet -
        # nothing about the wire or the console actually limits this, it
        # was purely this loop's own pacing. Draining everything that's
        # piled up and coalescing by address means a burst of fader-drag
        # ticks for the same channel only sends its final value instead
        # of working through every stale intermediate one - queries
        # ("/address/?") are kept in their own bucket per address so one
        # landing between two drag ticks can never cause a set to that
        # same address to be silently dropped.
        pending = {}
        order = []

        while True:
            try:
                command = self.command_queue.get_nowait()
            except queue.Empty:
                break

            address = self.command_address(command)
            key = (address, address.endswith("/?"))

            if key not in pending:
                order.append(key)

            pending[key] = command

        sent = 0

        for key in order:
            if self.bridge_only and key[0] not in self.BRIDGE_ONLY_ALLOWED:
                continue

            if sent and not sent % self.SEND_BURST:
                time.sleep(self.SEND_BURST_GAP)

            self.send_command(pending[key])
            sent += 1

    @staticmethod
    def command_address(command):
        if isinstance(command, tuple):
            return command[0]

        return command.split(maxsplit=1)[0]

    def send_command(self, command):
        # A queued command is either the plain "address arg arg" string
        # that nearly all traffic uses, or an (address, [args]) tuple for
        # anything splitting on whitespace would mangle - a channel name
        # with a space in it being the case that forced the second form.
        # A third element, the type tags, pins the OSC types exactly.
        types = None

        if isinstance(command, tuple):
            address, args = command[0], command[1]
            if len(command) > 2:
                types = command[2]
        else:
            parts = command.split()
            address = parts[0]
            args = [self.parse_arg(part) for part in parts[1:]]

        # send_osc logs it - this used to log every command a second time.
        self.send_osc(address, args, types)

    @staticmethod
    def parse_arg(value):
        try:
            return float(value)
        except ValueError:
            return value

    def stop(self):
        self.running = False


def build_aux_list(worker, hidden=None):
    hidden = hidden or set()
    aux_modes = worker.cache.get("/Console/Aux_Outputs/modes", [])
    aux_list = []

    for i in range(1, len(aux_modes) + 1):
        name_key = f"/Aux_Outputs/{i}/Buss_Trim/name"
        name = worker.cache[name_key][0] \
            if name_key in worker.cache else f"Aux {i}"

        if name in hidden:
            continue

        aux_list.append((i, name))

    return aux_list


def is_mouse_back_button(event):
    """Whether a button press is the mouse's side "back" button.

    Tk 9 numbers the side buttons 8 (back) and 9 (forward) on every
    platform, and so does Tk 8.6 on X11 - where 4 and 5 are the scroll
    wheel. Tk 8.6 on Windows numbers back 4 instead (its wheel is a
    MouseWheel event, not a button), so 4 only counts there: anywhere
    else it would close a page on every scroll up.

    Checked on a catch-all <ButtonPress> rather than bound as
    "<Button-8>", because Tk 8.6 rejects any button number above 5 in a
    binding even though it delivers the press itself.
    """
    if event.num == 8:
        return True

    return event.num == 4 and sys.platform == "win32" and tk.TkVersion < 9


def panel_bg(widget):
    # sv_ttk themes ttk widgets automatically, but plain tk widgets
    # (Canvas, Scale) need their background matched by hand so they
    # don't show up as a mismatched gray/white square against the theme.
    # sv_ttk exposes its palette only as Tcl array variables, not
    # through the standard ttk::style lookup mechanism.
    #
    # CLMix is dark at all times, so it is always sv_ttk's dark palette.
    return widget.tk.eval("set ttk::theme::sv_dark::colors(-bg)")


def panel_fg(widget):
    return widget.tk.eval("set ttk::theme::sv_dark::colors(-fg)")


def stripe_bg(widget):
    # A subtle alternate background for banding groups of rows apart -
    # reuses the exact shades sv_ttk itself uses for its own popup menus
    # (one perceptual step off the base background).
    return "#292929"


def section_bg(widget):
    # The ground the channel strips sit on - a step darker than the
    # window's own background, so every strip (including
    # the un-striped ones, which used to be exactly panel_bg and so
    # melted into the page) reads as its own rounded panel raised off
    # the section rather than as part of it.
    return "#0d0d0d"


def channel_bg(widget):
    # The un-striped strip's own tone - also a step darker than the
    # window background, sitting between section_bg below it and
    # stripe_bg's alternate above it, so the two parities still band
    # apart while both stay visible against the darker section.
    return "#1a1a1a"


def configure_section_styles(widget):
    """Point the "Section.*" ttk styles at the current section color.

    ttk widgets take their background from the style, not from a
    per-instance option, so the frames that make up the mixer section
    need a style of their own to sit on section_bg instead of the theme's
    lighter window background. Called on build and again whenever sv_ttk
    re-sources its theme underneath us.

    Labels are the exception and stay plain tk.Label: sv_ttk's themes are
    clam-parented, and a clam ttk.Label paints the *root* style's
    background behind its text no matter what a derived style sets, so a
    ttk.Label here would sit in a visible lighter box.
    """
    style = ttk.Style()
    section = section_bg(widget)

    style.configure("Section.TFrame", background=section)
    style.configure("Section.TSeparator", background=section)


def _blend_hex(color, toward, amount):
    """color moved amount (0..1) of the way toward another "#rrggbb" -
    how a shade is faked on a Tk canvas, which has no transparency."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(toward[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(
        f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b)
    )


def accent_color(widget):
    # sv_ttk's own selection/accent blue, reused so the plain tk widgets
    # below (Scale, Button - ttk versions of these render their trough/
    # fill via fixed PNG image assets sv_ttk ships, which a ttk style's
    # "background" option cannot recolor per-instance at all) still look
    # like they belong to the theme instead of a guessed hardcoded blue.
    return widget.tk.eval("set ttk::theme::sv_dark::colors(-selbg)")


def _cumulative_weighted_fractions(gap_count):
    # Fraction 0 (bottom) .. 1 (top) at each of gap_count+1 points, with
    # gap widths growing 1, 2, 3, ... toward the top - the same "packed
    # tight near -infinity, spread out near unity" shape as a printed
    # fader scale, generalized to a continuous 0..1 range.
    total_weight = gap_count * (gap_count + 1) / 2
    fractions = [0.0]

    for weight in range(1, gap_count + 1):
        fractions.append(fractions[-1] + weight / total_weight)

    return fractions


class RoundSlider:
    """Canvas-drawn slider - a rounded pill track plus a round thumb,
    matching sv_ttk's ttk.Scale look. ttk.Scale itself can't be used for
    the per-channel colors AuxLevelsPanel needs: sv_ttk renders both the
    trough and the slider as fixed PNG image assets (see
    sv_ttk/theme/*.tcl), so a ttk style's "background" option has no
    visual effect on them at all - and plain tk.Scale, while colorable,
    defaults to whole-number resolution (breaking a 0..1-range fader)
    and pages toward a trough click instead of jumping straight to it,
    both requiring workarounds of their own.

    Exposes the same get/set/configure/bind/pack surface AuxLevelsPanel
    already used for tk.Scale - including pack_forget/winfo_manager, so a
    slider can be taken off a strip and put back - so call sites only
    needed the constructor swapped, plus value_at() for the press/drag
    handlers to map a click coordinate to a value directly (replacing the
    old cget-based _scale_value_at, which assumed tk.Scale's own trough
    geometry).

    Note it is a plain wrapper, not a Widget subclass: it forwards to the
    canvas it owns rather than inheriting Tk's API, so anything a call
    site needs has to be forwarded explicitly. Passing one where Tk
    itself expects a widget (pack's own before=/after=, for instance)
    needs .canvas.
    """

    THUMB_RADIUS = 9
    TRACK_THICKNESS = 6

    def __init__(self, parent, orient, from_, to, length,
                 bg, troughcolor, thumb_color, command=None):
        self.orient = orient
        self.from_value = from_
        self.to_value = to
        self.length = length
        self.command = command
        self._value = from_
        self._track_color = troughcolor
        self._thumb_color = thumb_color

        pad = self.THUMB_RADIUS + 2
        width, height = (pad * 2, length) if orient == "vertical" else (length, pad * 2)

        self.canvas = tk.Canvas(
            parent, width=width, height=height, bg=bg, highlightthickness=0
        )
        self.canvas.bind("<Configure>", lambda event: self._redraw())
        self._redraw()

    def pack(self, **kwargs):
        self.canvas.pack(**kwargs)

    def pack_forget(self):
        self.canvas.pack_forget()

    def winfo_manager(self):
        # "" while unpacked, "pack" once packed - the standard Tk way to
        # ask whether a widget is currently on screen.
        return self.canvas.winfo_manager()

    def bind(self, sequence, func, add=None):
        return self.canvas.bind(sequence, func, add=add)

    def configure(self, bg=None, troughcolor=None, activebackground=None, **_ignored):
        if bg is not None:
            self.canvas.configure(bg=bg)
        if troughcolor is not None:
            self._track_color = troughcolor
        if activebackground is not None:
            self._thumb_color = activebackground
        self._redraw()

    def resize(self, length):
        self.length = length

        if self.orient == "vertical":
            self.canvas.configure(height=length)
        else:
            self.canvas.configure(width=length)

        self._redraw()

    def get(self):
        return self._value

    def set(self, value):
        low, high = sorted((self.from_value, self.to_value))
        self._value = min(high, max(low, value))
        self._move_thumb()

        # Matches tk.Scale's own behavior: .set() fires the command
        # regardless of whether the caller is the user dragging or code
        # updating the value programmatically - AuxLevelsPanel relies on
        # this (its suppress_send flag exists specifically to no-op the
        # command during a programmatic set rather than needing a
        # separate "set without firing" method).
        if self.command is not None:
            self.command(self._value)

    def value_at(self, coordinate):
        pad = self.THUMB_RADIUS
        span = self.length - 2 * pad
        fraction = 0.0 if span <= 0 else (coordinate - pad) / span
        fraction = min(1.0, max(0.0, fraction))
        return self.from_value + fraction * (self.to_value - self.from_value)

    def _fraction(self):
        span = self.to_value - self.from_value
        return 0.0 if span == 0 else (self._value - self.from_value) / span

    def _thumb_centre(self):
        r = self.THUMB_RADIUS
        fraction = self._fraction()

        if self.orient == "vertical":
            cx = int(self.canvas["width"]) / 2
            y0, y1 = r, self.length - r
            return cx, round(y0 + fraction * (y1 - y0))

        cy = int(self.canvas["height"]) / 2
        x0, x1 = r, self.length - r
        return round(x0 + fraction * (x1 - x0)), cy

    def _move_thumb(self):
        """Slide the existing thumb rather than rebuilding the canvas.

        set() runs for every mouse-move of a drag and for every echo from
        the console, so it only moves the one item - and only when the
        thumb actually lands on a different pixel, since any coords()
        call, even a no-op one, makes Tk repaint the canvas.
        """
        centre = self._thumb_centre()

        if centre == self._thumb_drawn_at:
            return

        self._thumb_drawn_at = centre
        cx, cy = centre
        r = self.THUMB_RADIUS
        self.canvas.coords(self._thumb, cx - r, cy - r, cx + r, cy + r)

    def _redraw(self):
        self.canvas.delete("all")
        r = self.THUMB_RADIUS

        if self.orient == "vertical":
            cx = int(self.canvas["width"]) / 2
            track = (cx, r, cx, self.length - r)
        else:
            cy = int(self.canvas["height"]) / 2
            track = (r, cy, self.length - r, cy)

        self.canvas.create_line(
            *track, width=self.TRACK_THICKNESS,
            capstyle=tk.ROUND, fill=self._track_color
        )
        cx, cy = self._thumb_drawn_at = self._thumb_centre()
        self._thumb = self.canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r, fill=self._thumb_color, outline=""
        )



def _rounded_rect(canvas, x0, y0, x1, y1, radius, **kwargs):
    """Draw a rounded rectangle - Tk's canvas has no such primitive, so
    it's a polygon whose corner points are doubled up and then smoothed:
    the duplicate point pins the curve to the corner while the two
    inset points either side of it become the arc's endpoints.
    """
    radius = max(0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    points = [
        x0 + radius, y0,
        x1 - radius, y0,
        x1, y0,
        x1, y0 + radius,
        x1, y1 - radius,
        x1, y1,
        x1 - radius, y1,
        x0 + radius, y1,
        x0, y1,
        x0, y1 - radius,
        x0, y0 + radius,
        x0, y0,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class RoundedPanel:
    """A rounded-corner container: a Canvas that paints the panel shape,
    with a plain Frame floating on top of it holding the real content.
    tk.Frame has no corner-radius option of any kind, and canvas window
    items always stack above drawn items, so the shape underneath shows
    through only at the corners the frame's own rectangle leaves free.

    Content goes into .inner (the Frame), not the panel itself - it is a
    plain wrapper rather than a Widget subclass, so anything a call site
    needs from the canvas has to be forwarded explicitly (.canvas for
    places Tk itself wants a widget, such as pack's before=/after=).
    """

    RADIUS = 12

    # How far the painted panel extends past its content on every side -
    # what gives the strip a margin of its own color below the Mute
    # button instead of the color stopping at the button's edge.
    PADDING = 7

    def __init__(self, parent, bg, outer_bg):
        self._bg = bg
        self._shape = None

        self.canvas = tk.Canvas(parent, highlightthickness=0, bg=outer_bg)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.canvas.create_window(
            self.PADDING, self.PADDING, window=self.inner, anchor="nw"
        )

        # The frame's requested size drives the canvas size, and the
        # canvas's actual size (which pack's fill= can stretch past that)
        # drives the painted shape - so a strip packed fill="y" keeps its
        # color all the way down instead of ending where its content does.
        self.inner.bind("<Configure>", lambda event: self._resize())
        self.canvas.bind("<Configure>", lambda event: self._redraw())
        self._resize()

    def pack(self, **kwargs):
        self.canvas.pack(**kwargs)

    def pack_forget(self):
        self.canvas.pack_forget()

    def configure(self, bg=None, outer_bg=None):
        if bg is not None:
            self._bg = bg
            self.inner.configure(bg=bg)
        if outer_bg is not None:
            self.canvas.configure(bg=outer_bg)
        self._redraw()

    config = configure

    def _resize(self):
        self.canvas.configure(
            width=self.inner.winfo_reqwidth() + self.PADDING * 2,
            height=self.inner.winfo_reqheight() + self.PADDING * 2,
        )
        self._redraw()

    def _redraw(self):
        if self._shape is not None:
            self.canvas.delete(self._shape)

        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()

        # Before the first map winfo_width() reports 1; the <Configure>
        # that follows redraws at the real size.
        if width <= 1 or height <= 1:
            width = int(self.canvas["width"])
            height = int(self.canvas["height"])

        self._shape = _rounded_rect(
            self.canvas, 0, 0, width - 1, height - 1, self.RADIUS,
            fill=self._bg, outline=""
        )


class RoundButton:
    """Canvas-drawn button with rounded corners. tk.Button has no
    corner-radius option, and sv_ttk's ttk.Button paints its fill from
    fixed PNG assets a style's "background" cannot recolor - so neither
    can be both rounded and per-channel colored the way the Mute buttons
    need to be.

    Mirrors the slice of tk.Button's surface the call sites already use
    (config/configure/cget for text and colors, pack), plus .canvas for
    places Tk itself wants a widget.
    """

    RADIUS = 8

    def __init__(self, parent, text, width, height,
                 bg, fg, outer_bg, command=None):
        self._text = text
        self._bg = bg
        self._fg = fg
        self.command = command

        self.canvas = tk.Canvas(
            parent, width=width, height=height,
            highlightthickness=0, bg=outer_bg
        )
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Configure>", lambda event: self._redraw())
        self._redraw()

    def pack(self, **kwargs):
        self.canvas.pack(**kwargs)

    def pack_forget(self):
        self.canvas.pack_forget()

    def configure(self, text=None, bg=None, fg=None, outer_bg=None,
                  activebackground=None, activeforeground=None, **_ignored):
        # AuxLevelsPanel re-applies every mute's colors several times a
        # second whether or not they moved, and a redraw rebuilds the
        # canvas from scratch - so an unchanged configure does nothing.
        changed = False

        if text is not None and text != self._text:
            self._text = text
            changed = True
        if bg is not None and bg != self._bg:
            self._bg = bg
            changed = True
        if fg is not None and fg != self._fg:
            self._fg = fg
            changed = True
        if outer_bg is not None and outer_bg != self.canvas.cget("bg"):
            # What shows through outside the rounded shape - the strip's
            # own background, which changes with the theme.
            self.canvas.configure(bg=outer_bg)
            changed = True

        if changed:
            self._redraw()

    config = configure

    def cget(self, option):
        if option == "text":
            return self._text
        if option == "bg" or option == "background":
            return self._bg
        if option == "fg" or option == "foreground":
            return self._fg
        return self.canvas.cget(option)

    def _on_release(self, event):
        # Only a release still over the button counts, matching how a
        # real button lets you slide off it to cancel the press.
        inside = 0 <= event.x < self.canvas.winfo_width() \
            and 0 <= event.y < self.canvas.winfo_height()

        if inside and self.command is not None:
            self.command()

    def _redraw(self):
        self.canvas.delete("all")

        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()

        if width <= 1 or height <= 1:
            width = int(self.canvas["width"])
            height = int(self.canvas["height"])

        _rounded_rect(
            self.canvas, 0, 0, width - 1, height - 1, self.RADIUS,
            fill=self._bg, outline=""
        )
        self.canvas.create_text(
            width / 2, height / 2, text=self._text, fill=self._fg
        )


class AuxLevelsPanel:
    # Mute colours, bank buttons and the post-snapshot resync.
    REFRESH_MS = 150

    # Faders and pans following the console - see refresh_faders. The
    # same beat as the meters, so a fader moved elsewhere glides.
    FADER_REFRESH_MS = 33

    # How long to wait for /Layout/Layout/Banks replies before giving up
    # and showing every channel instead. The opening bank comes from the
    # console's own layout, which is only asked for once loading
    # finishes, so it is never known at load time - but a console that
    # reports no banks at all must not leave the operator staring at an
    # empty window.
    BANK_WAIT_SECONDS = 2.0
    LEVEL_EPSILON = 0.005

    # How long after the user releases a slider we keep ignoring
    # mixer-reported levels for it, so a stale/in-flight echo of an
    # earlier drag position can't snap it back and make it feel jumpy.
    DRAG_GRACE_SECONDS = 0.3

    TOP_DB = 10.0
    BOTTOM_DB = -150.0

    # Pixel length of the level slider's trough - shared with the ruler
    # and the meter drawn beside it. This is the *minimum*: the strips
    # stretch to whatever height the window gives them (self.level_length
    # holds the live value), and MainWindow's minsize keeps the window
    # from ever shrinking below the height that yields this.
    LEVEL_LENGTH = 220

    # Padding inside channels_frame, subtracted when working out how much
    # height is actually left for a fader.
    CHANNELS_FRAME_PAD = 10

    # The fader's dB<->position curve (_fraction_to_db / _db_to_fraction
    # below) is a piecewise-linear interpolation through these points,
    # using LEVEL_TICK_FRACTIONS for each one's position - so dragging
    # the fader to where a ruler number sits reports that exact dB value,
    # matching a printed fader scale: packed tight near -infinity, spread
    # out near unity.
    LEVEL_TICKS = [
        (BOTTOM_DB, "∞"),
        (-60.0, "60"),
        (-50.0, "50"),
        (-40.0, "40"),
        (-30.0, "30"),
        (-20.0, "20"),
        (-10.0, "10"),
        (-5.0, "5"),
        (0.0, "0"),
        (5.0, "5"),
        (TOP_DB, "10"),
    ]
    LEVEL_TICK_FRACTIONS = _cumulative_weighted_fractions(len(LEVEL_TICKS) - 1)

    # Keeps the top/bottom tick labels (+10, ∞) from being clipped by the
    # canvas edge, since their text is vertically centered on the exact
    # top/bottom endpoints otherwise.
    LEVEL_TICK_INSET = 4

    # Total ruler width, and where each tick's connector line (pointing
    # from the number toward the fader track) starts - matching the
    # reference photo's numbers-then-line-to-the-fader look.
    LEVEL_RULER_WIDTH = 26
    LEVEL_TICK_LINE_START = 16

    # Meter bar drawn beside each fader. The console's meter feed spans
    # 0..-60 dB (see MixerWorker.decode_meter), matching the scale printed
    # on the console's own meters - deliberately NOT the fader's own
    # -150..+10 dB scale, so the two are not interchangeable and the meter
    # is not drawn against the fader's ruler.
    METER_WIDTH = 10
    METER_FLOOR_DB = -60.0

    # Mute button size in pixels (RoundButton is canvas-drawn, so it has
    # no character-width option like tk.Button did) - close to the
    # fader/ruler/meter row's own width, so hiding the wider pan slider
    # on a mono aux doesn't leave the button sticking out past the row.
    MUTE_WIDTH = 62
    MUTE_HEIGHT = 24

    # The pan slider's length - the widest thing in a strip, and so also
    # where a channel name wraps rather than widening the strip past it.
    PAN_LENGTH = 90

    # Lines every channel name gets, used or not. The same on every strip
    # so a two-line name doesn't push its fader below its neighbours',
    # and so _strip_chrome_height can read the height off any one label.
    NAME_LINES = 2

    # pady the pan slider and the Mute button are packed with. Counted
    # again in _strip_chrome_height, so the two have to agree.
    STRIP_PAN_PAD = 6
    STRIP_MUTE_PAD = 4

    # A stereo channel draws two bars inside that same total width rather
    # than widening its canvas, so a bank of mixed mono and stereo strips
    # still lines up as even columns - fader, ruler and meter keep
    # identical geometry either way, and the split reads as "this channel
    # is stereo" without the strip jumping width.
    #
    # Consequently every per-meter dict below (slices, peak items and all
    # the ballistics state) is keyed by (channel, leg) rather than by
    # channel: a stereo strip's two bars animate independently, exactly
    # as two mono strips would. self.channel_legs holds each channel's
    # legs, mirroring what MixerWorker actually subscribed.
    METER_STEREO_GAP = 2

    # Colour ramp sampled from the Q225's own meters: deep blue at the
    # bottom, through cyan and green, yellow-green near -14, into red for
    # the last few dB. Stops are in dB (not fractions) so the colours stay
    # tied to real levels if METER_FLOOR_DB ever changes.
    METER_GRADIENT = (
        (-60.0, (0x0A, 0x30, 0xC8)),
        (-46.0, (0x00, 0xA0, 0xE8)),
        (-34.0, (0x00, 0xD2, 0x4A)),
        (-20.0, (0x7A, 0xDA, 0x00)),
        (-14.0, (0xD8, 0xD0, 0x00)),
        (-10.0, (0xE8, 0x40, 0x1C)),
        (0.0,   (0xFF, 0x1A, 0x10)),
    )

    # Unlit slices keep their gradient hue at low brightness, which is
    # what gives the console's meters their dark-red-over-dark-blue look
    # when idle rather than a flat grey trough.
    METER_DIM_FACTOR = 0.22

    # Peak-hold marker, kept near-white so it reads against every part
    # of the gradient including the red top.
    METER_PEAK_COLOR = "#e6edf3"

    # The bar is built from fixed slices toggled lit/unlit rather than
    # redrawn each frame: only the few slices the level actually crossed
    # get touched, which is what makes a 30fps refresh across a full bank
    # affordable in Tk. Each leg is one image - see _build_meter_slices.
    METER_SLICE_H = 2

    # Ballistics, in the classic attack/release shape of a hardware
    # programme meter: the bar is ALWAYS falling, and each arriving
    # sample pushes it back up. It never parks on a level and waits.
    #
    # This is why MixerWorker keeps meter_seq. A sample is a one-shot
    # push, not a level to settle on: once the bar has risen to it the
    # sample is spent, and only the next packet lifts the bar again.
    # Re-reading the same latched value every frame would hold the bar
    # up forever, which is exactly the parking this replaces.
    #
    # Rise is fast but not instantaneous: snapping straight to the new
    # value was the one movement in the bar that wasn't animated, which
    # read as a glitch next to the smooth fall. ~0.045s settles inside
    # about five frames - still immediate to the eye, but a slide.
    #
    # METER_RISE_MIN_DB_PER_SEC has to stay small. The wire quantises to
    # 3 dB, so most real movement is a single 3 dB step; a floor big
    # enough to cross that in one frame would snap exactly the case that
    # happens most often, leaving only rare large jumps looking smooth.
    #
    # Release is a flat dB/sec, not a time constant: it decays towards
    # the floor rather than towards a target, so there is no gap for a
    # tau to be proportional to - an exponential would sag hardest at
    # exactly the loud levels where the sag is most visible. The rate is
    # the one number to turn if the meter feels too twitchy or too slow,
    # and it trades off in two directions:
    #   - too fast, and the bar visibly sags between packets (with music
    #     the RMS field changes on roughly every other frame, so the bar
    #     free-falls ~70ms at a time - 40 dB/sec is ~2.8 dB of dip, about
    #     one wire step, which reads as the meter breathing rather than
    #     as flicker);
    #   - too slow, and silence takes too long to clear. 40 dB/sec walks
    #     the full 60 dB scale in 1.5s; an earlier 32 dB/sec fall was
    #     already judged laggy against the console's own meters.
    METER_REFRESH_MS = 33
    METER_RISE_TAU_SECONDS = 0.045
    METER_RISE_MIN_DB_PER_SEC = 30.0
    METER_RELEASE_DB_PER_SEC = 40.0
    METER_PEAK_HOLD_SECONDS = 0.9
    METER_PEAK_FALL_DB_PER_SEC = 40.0

    @classmethod
    def _fraction_to_db(cls, fraction):
        fraction = min(1.0, max(0.0, fraction))
        fractions = cls.LEVEL_TICK_FRACTIONS

        for i in range(len(fractions) - 1):
            f0, f1 = fractions[i], fractions[i + 1]

            if fraction <= f1:
                db0, db1 = cls.LEVEL_TICKS[i][0], cls.LEVEL_TICKS[i + 1][0]
                t = (fraction - f0) / (f1 - f0)
                return db0 + t * (db1 - db0)

        return cls.TOP_DB

    @classmethod
    def _db_to_fraction(cls, db):
        ticks = cls.LEVEL_TICKS
        fractions = cls.LEVEL_TICK_FRACTIONS

        if db <= ticks[0][0]:
            return 0.0

        if db >= ticks[-1][0]:
            return 1.0

        for i in range(len(ticks) - 1):
            db0, db1 = ticks[i][0], ticks[i + 1][0]

            if db <= db1:
                t = (db - db0) / (db1 - db0)
                return fractions[i] + t * (fractions[i + 1] - fractions[i])

        return 1.0

    # The mixer's own send_pan values run 0.0 (hard left) to 1.0 (hard
    # right) with 0.5 as center. The UI (and double-click reset) use the
    # more conventional -1.0..1.0 with 0.0 as center, so every value
    # crossing the OSC boundary needs converting.
    @staticmethod
    def _wire_pan_to_ui(value):
        return round((value - 0.5) * 2, 2)

    @staticmethod
    def _ui_pan_to_wire(value):
        return round((value / 2) + 0.5, 2)

    def __init__(self, master, command_queue, get_hidden_auxes=None):
        self.master = master
        self.command_queue = command_queue
        self.get_hidden_auxes = get_hidden_auxes or (lambda: set())

        self.worker = None
        self.all_channels = []
        self.channels = []
        self.aux_list = []

        self.sliders = {}
        self.level_rulers = {}
        self.channel_meters = {}
        self.channel_legs = {}
        self.meter_images = {}
        self.meter_leg_spans = {}
        self.meter_peak_items = {}
        self.meter_peak_drawn = {}
        self.meter_lit = {}
        self.meter_shown = {}
        self.meter_target = {}
        self.meter_rising = {}
        self.meter_seen_seq = {}
        self.meter_peak = {}
        self.meter_peak_at = {}
        self.pan_sliders = {}
        self.mute_buttons = {}
        self.channel_columns = {}
        self.channel_fader_rows = {}
        self.channel_name_labels = {}
        self.channel_parity = {}
        self.level_length = self.LEVEL_LENGTH
        self.suppress_send = False
        self.dragging = set()
        self.drag_released_at = {}
        self.pan_dragging = set()
        self.pan_drag_released_at = {}
        self.bank_names_shown = None
        # Which bank is on screen, and when we started waiting for the
        # console to tell us what the banks are. See _open_default_bank().
        self.current_bank = None
        self._bank_wait_started_at = None
        # The bank to reopen once a resync's layout lands - see
        # on_mixer_resynced.
        self._preferred_bank = None
        # Last worker.snapshot_epoch this panel has re-queried for.
        self._snapshot_epoch_seen = 0
        self.meter_ticked_at = time.monotonic()
        # Set by MainWindow while a page slides or covers the mixer: the
        # meters are out of sight then, and redrawing them 30 times a
        # second only takes frames away from the slide.
        self.meters_paused = False

        self.build_ui()

        self.master.after(self.REFRESH_MS, self.refresh_levels)
        self.master.after(self.FADER_REFRESH_MS, self.refresh_faders)
        self.master.after(self.METER_REFRESH_MS, self.refresh_meters)

    def build_ui(self):
        configure_section_styles(self.master)

        self.top_bar = ttk.Frame(
            self.master, padding=10, style="Section.TFrame"
        )
        self.top_bar.pack(fill="x")

        section = section_bg(self.master)
        fg = panel_fg(self.master)

        self.aux_bus_label = tk.Label(
            self.top_bar, text="Aux Bus", bg=section, fg=fg
        )
        self.aux_bus_label.pack(side="left")

        self.aux_combo = ttk.Combobox(self.top_bar, values=[], state="readonly")
        self.aux_combo.pack(side="left", padx=10)
        self.aux_combo.bind("<<ComboboxSelected>>", self.on_aux_selected)

        ttk.Separator(
            self.top_bar, orient="vertical", style="Section.TSeparator"
        ).pack(side="left", fill="y", padx=10)

        self.bank_label = tk.Label(
            self.top_bar, text="Bank", bg=section, fg=fg
        )
        self.bank_label.pack(side="left")

        self.banks_frame = ttk.Frame(self.top_bar, style="Section.TFrame")
        self.banks_frame.pack(side="left", padx=10)

        canvas_container = ttk.Frame(self.master, style="Section.TFrame")
        canvas_container.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(
            canvas_container, highlightthickness=0, bg=section_bg(self.master)
        )
        h_scroll = ttk.Scrollbar(
            canvas_container, orient="horizontal", command=self.canvas.xview
        )
        self.canvas.configure(xscrollcommand=h_scroll.set)

        self.canvas.pack(side="top", fill="both", expand=True)
        h_scroll.pack(side="bottom", fill="x")

        self.channels_frame = ttk.Frame(
            self.canvas, padding=self.CHANNELS_FRAME_PAD,
            style="Section.TFrame"
        )
        self.channels_window = self.canvas.create_window(
            (0, 0), window=self.channels_frame, anchor="nw"
        )
        self.channels_frame.bind(
            "<Configure>",
            lambda event: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")
            )
        )

        # A canvas window item is only as tall as the widget inside it
        # asks to be, so without this the strip row would keep its own
        # height and leave dead section below it. Forcing the item to the
        # canvas's height instead is what gives the columns' fill="y"
        # something to fill, and so lands them on the window's bottom
        # edge; _fit_level_length then spends the new height on the
        # faders rather than on padding.
        self.canvas.bind("<Configure>", self._on_canvas_resize)

    def _on_canvas_resize(self, event):
        self.canvas.itemconfigure(self.channels_window, height=event.height)
        self._fit_level_length(event.height)

    def _strip_chrome_height(self):
        """Height a strip spends on everything that is not the fader.

        Summed from the individual widgets rather than taken as (the
        strip's requested height - the fader's): Tk recomputes a parent's
        requested height at idle, so straight after the pan slider is
        packed or unpacked the strip still reports its previous layout.
        Sizing the fader off that number overruns the strip by exactly the
        pan slider's height, which pushes the Mute button off the bottom
        of the window - the widgets summed here each keep a requested
        height of their own that is correct the moment it changes.
        """
        channel = next(iter(self.channel_columns), None)

        if channel is None:
            return None

        chrome = self.channel_name_labels[channel].winfo_reqheight()
        chrome += self.STRIP_MUTE_PAD + self.MUTE_HEIGHT

        pan_slider = self.pan_sliders.get(channel)

        # winfo_manager() is "" while unpacked - a hidden pan slider costs
        # the strip nothing, and the fader gets that height instead.
        if pan_slider is not None and pan_slider.winfo_manager():
            chrome += self.STRIP_PAN_PAD + pan_slider.canvas.winfo_reqheight()

        return chrome

    def _fit_level_length(self, canvas_height):
        chrome = self._strip_chrome_height()

        if chrome is None:
            return

        length = (
            canvas_height
            - 2 * self.CHANNELS_FRAME_PAD
            - 2 * RoundedPanel.PADDING
            - chrome
        )
        length = max(self.LEVEL_LENGTH, length)

        if length == self.level_length:
            return

        self.level_length = length

        for channel in self.channel_columns:
            ruler = self.level_rulers.get(channel)
            if ruler is not None:
                ruler.configure(height=length)
                self._draw_level_ruler(ruler)

            slider = self.sliders.get(channel)
            if slider is not None:
                slider.resize(length)

            meter = self.channel_meters.get(channel)
            if meter is not None:
                # The slice count is a function of the length, so the bar
                # is rebuilt rather than stretched; refresh_meters relights
                # it on its next tick from the ballistics state, which is
                # keyed by (channel, leg) and survives untouched.
                meter.configure(height=length)
                meter.delete("all")
                self._build_meter_slices(
                    channel, meter, self.channel_legs[channel]
                )

    def apply_theme(self):
        section = section_bg(self.master)
        self.canvas.configure(bg=section)
        configure_section_styles(self.master)

        fg = panel_fg(self.master)
        accent = accent_color(self.master)

        for label in (self.aux_bus_label, self.bank_label):
            label.configure(bg=section, fg=fg)

        for channel, column in self.channel_columns.items():
            column_bg = self._channel_bg(self.channel_parity.get(channel, False))
            column.configure(bg=column_bg, outer_bg=section)

            label = self.channel_name_labels.get(channel)
            if label is not None:
                label.configure(bg=column_bg, fg=fg)

            fader_row = self.channel_fader_rows.get(channel)
            if fader_row is not None:
                fader_row.configure(bg=column_bg)

            ruler = self.level_rulers.get(channel)
            if ruler is not None:
                ruler.configure(bg=column_bg)
                self._draw_level_ruler(ruler)

            meter = self.channel_meters.get(channel)
            if meter is not None:
                # Only the canvas backing needs recolouring - the bar
                # images carry their own gradient, which is theme-independent.
                meter.configure(bg=column_bg)

            track_color = self._track_color(column_bg)

            slider = self.sliders.get(channel)
            if slider is not None:
                slider.configure(bg=column_bg, activebackground=accent, troughcolor=track_color)

            pan_slider = self.pan_sliders.get(channel)
            if pan_slider is not None:
                pan_slider.configure(
                    bg=column_bg, activebackground=accent, troughcolor=track_color
                )

            button = self.mute_buttons.get(channel)
            if button is not None:
                bg, btn_fg = self._mute_button_colors(
                    channel, self._is_muted(channel)
                )
                button.configure(bg=bg, fg=btn_fg, outer_bg=column_bg)

    def on_mixer_loaded(self, worker):
        self.worker = worker

        channel_count = int(worker.cache["/Console/Input_Channels"][0])
        self.all_channels = list(range(1, channel_count + 1))

        # Deliberately empty rather than every channel. The console's
        # banks are not known yet - /Layout/Layout/Banks/? is only sent
        # as loading completes, and its replies land over the following
        # frames - so _open_default_bank() fills this in as soon as the
        # layout arrives. Building all 72 strips here just to replace
        # them a moment later is what made connecting expensive: it cost
        # a full set of widgets, a per-channel level/pan query for the
        # selected aux, and a meter subscription covering the whole
        # console, none of which survived the first bank selection.
        self.channels = []
        self.current_bank = None
        self._bank_wait_started_at = time.monotonic()
        # Adopt the console's current epoch rather than 0: loading has
        # just fetched everything, so there is nothing stale to correct.
        self._snapshot_epoch_seen = worker.snapshot_epoch

        self.aux_list = build_aux_list(worker, hidden=self.get_hidden_auxes())
        self.bank_names_shown = None

        self.aux_combo.configure(values=[name for _, name in self.aux_list])

        self.build_bank_buttons()
        self.build_channel_widgets()
        self.subscribe_meters()

        if self.aux_list:
            self.aux_combo.current(0)
            self.on_aux_selected()

    def subscribe_meters(self):
        # Only ever the channels actually on screen: this is a continuous
        # ~30Hz stream from the console, so subscribing all 72 would cost
        # bandwidth and redraws for strips nobody is looking at.
        if self.worker is not None:
            self.worker.subscribe_meters(self.channels)

    def on_mixer_resynced(self, worker):
        """Rebuild from what a resync pulled, keeping the operator's place.

        Like on_mixer_loaded, but the aux and the bank on screen stay
        selected where the desk still has them - the operator asked to
        refresh, not to be sent back to the start.
        """
        self.worker = worker

        channel_count = int(worker.cache["/Console/Input_Channels"][0])
        self.all_channels = list(range(1, channel_count + 1))

        self._preferred_bank = self.current_bank
        self.current_bank = None
        self.set_channels([])
        self._bank_wait_started_at = time.monotonic()
        self._snapshot_epoch_seen = worker.snapshot_epoch
        self.bank_names_shown = None
        self.build_bank_buttons()

        self.refresh_aux_list()

    def refresh_aux_list(self):
        # Called when the operator hides/shows an aux via the Aux window,
        # so the dropdown reflects it immediately rather than only after
        # the next reconnect.
        if self.worker is None:
            return

        previous_aux = self.current_aux()

        self.aux_list = build_aux_list(self.worker, hidden=self.get_hidden_auxes())
        self.aux_combo.configure(values=[name for _, name in self.aux_list])

        aux_indices = [index for index, _ in self.aux_list]

        if previous_aux in aux_indices:
            self.aux_combo.current(aux_indices.index(previous_aux))
        elif self.aux_list:
            self.aux_combo.current(0)
        else:
            self.aux_combo.set("")

        self.on_aux_selected()

    def on_mixer_disconnected(self):
        self.worker = None
        self.all_channels = []
        self.channels = []
        self.aux_list = []
        self.bank_names_shown = None
        # Which bank is on screen, and when we started waiting for the
        # console to tell us what the banks are. See _open_default_bank().
        self.current_bank = None
        self._bank_wait_started_at = None
        # The bank to reopen once a resync's layout lands - see
        # on_mixer_resynced.
        self._preferred_bank = None
        # Last worker.snapshot_epoch this panel has re-queried for.
        self._snapshot_epoch_seen = 0

        self.aux_combo.configure(values=[])
        self.aux_combo.set("")

        for child in self.channels_frame.winfo_children():
            child.destroy()

        for child in self.banks_frame.winfo_children():
            child.destroy()

        self.sliders = {}
        self.level_rulers = {}
        self.channel_meters = {}
        self.channel_legs = {}
        self.meter_images = {}
        self.meter_leg_spans = {}
        self.meter_peak_items = {}
        self.meter_peak_drawn = {}
        self.meter_lit = {}
        self.meter_shown = {}
        self.meter_target = {}
        self.meter_rising = {}
        self.meter_seen_seq = {}
        self.meter_peak = {}
        self.meter_peak_at = {}
        self.pan_sliders = {}
        self.mute_buttons = {}
        self.channel_columns = {}
        self.channel_fader_rows = {}
        self.channel_name_labels = {}
        self.channel_parity = {}
        self.dragging = set()
        self.drag_released_at = {}
        self.pan_dragging = set()
        self.pan_drag_released_at = {}

    def build_bank_buttons(self):
        bank_names = tuple(self.worker.banks.keys())

        if bank_names == self.bank_names_shown:
            return

        self.bank_names_shown = bank_names

        for child in self.banks_frame.winfo_children():
            child.destroy()

        for name in bank_names:
            ttk.Button(
                self.banks_frame,
                text=name,
                command=lambda n=name: self.select_bank(n)
            ).pack(side="left", padx=2)

    def _resync_after_snapshot(self):
        """Re-read what a snapshot recall just changed underneath us.

        Only the values a recall rewrites - levels, pans and mutes -
        and only for the strips actually on screen. Names, modes and
        the bank layout survive a recall, so re-reading those would be
        the expensive half of a reload for nothing.
        """
        if self.worker is None or not self.worker.is_alive():
            return

        if self.worker.snapshot_epoch == self._snapshot_epoch_seen:
            return

        self._snapshot_epoch_seen = self.worker.snapshot_epoch

        if not self.channels:
            return

        log("info", "Snapshot changed - refreshing levels, pans and mutes")

        # Queries send_level and send_on, plus send_pan when the aux
        # is stereo.
        self.on_aux_selected()

    def _open_default_bank(self):
        """Open the console's first bank once its layout has arrived.

        Polled from refresh_levels because the layout is pushed, not
        awaited: one /Layout/Layout/Banks message per bank, arriving
        after loading has already finished. The first one to land is the
        console's own first bank, which is what opens.
        """
        if self.current_bank is not None or self.channels:
            return

        bank_names = tuple(self.worker.banks.keys())
        waited = self._bank_wait_started_at is not None and \
            time.monotonic() - self._bank_wait_started_at > \
            self.BANK_WAIT_SECONDS

        if self._preferred_bank is not None:
            # After a resync: the banks arrive one message at a time, so
            # the one that was open may simply not have landed yet.
            if self._preferred_bank in bank_names:
                bank = self._preferred_bank
            elif waited and bank_names:
                bank = bank_names[0]
            else:
                bank = None

            if bank is not None:
                self._preferred_bank = None
                self.select_bank(bank)
                return

            if not waited:
                return

            self._preferred_bank = None

        if bank_names:
            self.select_bank(bank_names[0])
        elif self._bank_wait_started_at is not None and \
                time.monotonic() - self._bank_wait_started_at > \
                self.BANK_WAIT_SECONDS:
            # No banks at all: better every channel than a blank window.
            self._bank_wait_started_at = None
            self.set_channels(self.all_channels)

    def select_bank(self, bank_name):
        channels = self.worker.banks.get(bank_name)

        if not channels:
            return

        self.current_bank = bank_name
        self.set_channels(channels)

    def set_channels(self, channels):
        if channels == self.channels:
            return

        self.channels = channels

        for child in self.channels_frame.winfo_children():
            child.destroy()

        self.sliders = {}
        self.level_rulers = {}
        self.channel_meters = {}
        self.channel_legs = {}
        self.meter_images = {}
        self.meter_leg_spans = {}
        self.meter_peak_items = {}
        self.meter_peak_drawn = {}
        self.meter_lit = {}
        self.meter_shown = {}
        self.meter_target = {}
        self.meter_rising = {}
        self.meter_seen_seq = {}
        self.meter_peak = {}
        self.meter_peak_at = {}
        self.pan_sliders = {}
        self.mute_buttons = {}
        self.channel_columns = {}
        self.channel_fader_rows = {}
        self.channel_name_labels = {}
        self.channel_parity = {}
        self.dragging = set()
        self.drag_released_at = {}
        self.pan_dragging = set()
        self.pan_drag_released_at = {}

        self.build_channel_widgets()
        self.on_aux_selected()
        self.subscribe_meters()

    def build_channel_widgets(self):
        for index, i in enumerate(self.channels):
            name_key = f"/Input_Channels/{i}/Channel_Input/name"
            name = self.worker.cache[name_key][0] \
                if name_key in self.worker.cache else f"Ch {i}"

            # Alternating tone so adjacent channel strips read as visually
            # separate columns instead of blurring together - same idea
            # as AuxPanel's row striping and the Android app's per-item
            # background (ChannelAdapter.bindChannelState).
            is_alt = index % 2 == 1
            self.channel_parity[i] = is_alt
            column_bg = self._channel_bg(is_alt)
            track_color = self._track_color(column_bg)
            fg = panel_fg(self.master)
            accent = accent_color(self.master)

            # tk (not ttk) widgets for everything in this column: sv_ttk
            # renders Scale's trough and Button's fill as fixed PNG image
            # assets (see sv_ttk/theme/*.tcl), which a ttk style's
            # "background" option cannot recolor per-instance at all -
            # only plain tk widgets accept real background colors here.
            column = RoundedPanel(
                self.channels_frame, bg=column_bg,
                outer_bg=section_bg(self.master)
            )
            # No gap between strips: with the two parities banding them
            # apart and each one carrying its own PADDING of color, they
            # read as separate columns while touching, and a bank fits
            # that much more of itself on screen before scrolling.
            column.pack(side="left", fill="y")
            self.channel_columns[i] = column

            name_label = tk.Label(
                column.inner, text=name, bg=column_bg, fg=fg,
                wraplength=self.PAN_LENGTH, justify="center",
                height=self.NAME_LINES
            )
            name_label.pack()
            self.channel_name_labels[i] = name_label

            # A row (not the slider alone) so the ruler and the slider
            # share the same top edge - and therefore line up - regardless
            # of the name label's height above them.
            fader_row = tk.Frame(column.inner, bg=column_bg)
            fader_row.pack()
            self.channel_fader_rows[i] = fader_row

            ruler = tk.Canvas(
                fader_row, width=self.LEVEL_RULER_WIDTH,
                height=self.level_length,
                highlightthickness=0, bg=column_bg
            )
            ruler.pack(side="left", fill="y")
            self.level_rulers[i] = ruler
            self._draw_level_ruler(ruler)

            slider = RoundSlider(
                fader_row,
                orient="vertical",
                from_=1.0,
                to=0.0,
                length=self.level_length,
                bg=column_bg,
                troughcolor=track_color,
                thumb_color=accent,
                command=lambda value, channel=i:
                    self.on_slider_change(channel, value)
            )
            # Press and drag are handled entirely by hand (rather than
            # relying on a native widget's own click/drag handling) since
            # RoundSlider is Canvas-drawn, not an interactive widget on
            # its own - "break" stops the event from also reaching
            # anything else bound on the canvas.
            slider.bind(
                "<ButtonPress-1>",
                lambda event, channel=i, widget=slider:
                    self._on_scale_press(self.dragging, channel, widget, event.y)
            )
            slider.bind(
                "<B1-Motion>",
                lambda event, widget=slider: self._on_scale_motion(widget, event.y)
            )
            slider.bind(
                "<ButtonRelease-1>",
                lambda event, channel=i: self.on_slider_release(channel)
            )
            slider.pack(side="left")

            self.sliders[i] = slider

            meter = tk.Canvas(
                fader_row, width=self.METER_WIDTH, height=self.level_length,
                highlightthickness=0, bg=column_bg
            )
            meter.pack(side="left", padx=(3, 0))
            self.channel_meters[i] = meter
            # Legs come from the worker so the bars drawn here and the
            # slots it subscribes can never disagree about a channel.
            legs = self.worker.channel_legs(i)
            self.channel_legs[i] = legs
            self._build_meter_slices(i, meter, legs)

            pan_slider = RoundSlider(
                column.inner,
                orient="horizontal",
                from_=-1.0,
                to=1.0,
                length=self.PAN_LENGTH,
                bg=column_bg,
                troughcolor=track_color,
                thumb_color=accent,
                command=lambda value, channel=i:
                    self.on_pan_change(channel, value)
            )
            # Centred for display only, until the console's own value
            # arrives on the next refresh. Without suppress_send, set()
            # fires on_pan_change and writes centre to this send on the
            # desk - which on every bank opened overwrote the real pans of
            # the selected stereo aux.
            self.suppress_send = True
            pan_slider.set(0.0)
            self.suppress_send = False
            pan_slider.bind(
                "<ButtonPress-1>",
                lambda event, channel=i, widget=pan_slider:
                    self._on_scale_press(self.pan_dragging, channel, widget, event.x)
            )
            pan_slider.bind(
                "<B1-Motion>",
                lambda event, widget=pan_slider: self._on_scale_motion(widget, event.x)
            )
            pan_slider.bind(
                "<ButtonRelease-1>",
                lambda event, channel=i: self.on_pan_release(channel)
            )
            pan_slider.bind(
                "<Double-Button-1>",
                lambda event, channel=i: self.on_pan_double_click(channel)
            )
            pan_slider.pack(pady=(self.STRIP_PAN_PAD, 0))

            self.pan_sliders[i] = pan_slider

            # The label is fixed: fill color alone says whether the
            # channel is in the mix, matching the phone app's strip.
            mute_bg, mute_fg = self._mute_button_colors(i, muted=False)
            mute_btn = RoundButton(
                column.inner,
                text="MUTE",
                width=self.MUTE_WIDTH,
                height=self.MUTE_HEIGHT,
                bg=mute_bg,
                fg=mute_fg,
                outer_bg=column_bg,
                command=lambda channel=i: self.on_mute_toggle(channel)
            )
            mute_btn.pack(pady=(self.STRIP_MUTE_PAD, 0))

            self.mute_buttons[i] = mute_btn

        # Freshly built strips start at LEVEL_LENGTH; spend whatever the
        # window is already giving us before they are first drawn.
        self._fit_level_length(self.canvas.winfo_height())

    def _channel_bg(self, is_alt):
        return stripe_bg(self.master) if is_alt else channel_bg(self.master)

    def _track_color(self, column_bg):
        # A visible rail for the slider to ride on, without going back to
        # a flatly different-colored patch (the earlier complaint) - it's
        # blended from the column's own background toward the theme's fg,
        # so it's a subtle step off whatever tone that channel already
        # has rather than an unrelated fixed gray.
        r1, g1, b1 = self.master.winfo_rgb(column_bg)
        r2, g2, b2 = self.master.winfo_rgb(panel_fg(self.master))
        ratio = 0.35

        blended = tuple(
            round(c1 + (c2 - c1) * ratio) >> 8
            for c1, c2 in ((r1, r2), (g1, g2), (b1, b2))
        )
        return "#{:02x}{:02x}{:02x}".format(*blended)

    def _mute_button_colors(self, channel, muted):
        if muted:
            return "#c0392b", "white"

        # The opposite tone from its own column, so the button stands out
        # against the background instead of blending into it.
        is_alt = self.channel_parity.get(channel, False)
        return self._channel_bg(not is_alt), panel_fg(self.master)

    def _on_scale_press(self, dragging_set, channel, widget, coordinate):
        dragging_set.add(channel)
        widget.set(widget.value_at(coordinate))
        return "break"

    def _on_scale_motion(self, widget, coordinate):
        widget.set(widget.value_at(coordinate))
        return "break"

    def _draw_level_ruler(self, ruler):
        ruler.delete("all")
        fg = panel_fg(self.master)
        span = self.level_length - 2 * self.LEVEL_TICK_INSET

        # Same LEVEL_TICK_FRACTIONS the fader itself uses (_fraction_to_db
        # / _db_to_fraction), so a tick's printed position always matches
        # exactly where dragging the fader there reports that dB value.
        for (_db, label), fraction in zip(self.LEVEL_TICKS, self.LEVEL_TICK_FRACTIONS):
            y = self.LEVEL_TICK_INSET + (1 - fraction) * span
            ruler.create_line(
                self.LEVEL_TICK_LINE_START, y, self.LEVEL_RULER_WIDTH, y, fill=fg
            )
            ruler.create_text(
                2, y, text=label, anchor="w", fill=fg, font=("TkDefaultFont", 7)
            )

    def _meter_fraction(self, db):
        """dB -> 0..1 along the bar, clamped to the console's meter range."""
        span = -self.METER_FLOOR_DB
        return min(1.0, max(0.0, (db - self.METER_FLOOR_DB) / span))

    @classmethod
    def _meter_palette(cls, count):
        """(lit, dim) hex colours per slice, bottom-up.

        Cached per slice count rather than built once, since a strip that
        stretched with the window has more slices to colour - the ramp
        itself is defined by dB, so it re-derives to the same gradient at
        any resolution.
        """
        # Read out of cls.__dict__ rather than off cls, so a subclass
        # would build its own cache instead of filling the parent's.
        cache = cls.__dict__.get("_meter_palette_cache")

        if cache is None:
            cache = {}
            cls._meter_palette_cache = cache

        if count in cache:
            return cache[count]

        stops = cls.METER_GRADIENT
        lit = []
        dim = []

        for index in range(count):
            db = cls.METER_FLOOR_DB + (
                (index + 0.5) / count * -cls.METER_FLOOR_DB
            )

            # Linear interpolation between the two stops bracketing this
            # slice's dB - the ramp is defined by level, not by position.
            low, high = stops[0], stops[-1]
            for current, following in zip(stops, stops[1:]):
                if current[0] <= db <= following[0]:
                    low, high = current, following
                    break

            span = high[0] - low[0]
            ratio = 0.0 if span == 0 else (db - low[0]) / span
            rgb = [
                round(a + (b - a) * ratio) for a, b in zip(low[1], high[1])
            ]

            lit.append("#%02x%02x%02x" % tuple(rgb))
            dim.append("#%02x%02x%02x" % tuple(
                round(channel * cls.METER_DIM_FACTOR) for channel in rgb
            ))

        cache[count] = (lit, dim)
        return cache[count]

    @classmethod
    def _meter_leg_spans(cls, legs):
        """(x0, x1) for each leg, splitting one strip's meter width.

        A single leg gets the whole width; a stereo pair splits it with a
        gap between, keeping the strip the same width either way.
        """
        if len(legs) < 2:
            return {legs[0]: (0, cls.METER_WIDTH)}

        gaps = cls.METER_STEREO_GAP * (len(legs) - 1)
        bar = (cls.METER_WIDTH - gaps) // len(legs)

        return {
            leg: (index * (bar + cls.METER_STEREO_GAP),
                  index * (bar + cls.METER_STEREO_GAP) + bar)
            for index, leg in enumerate(legs)
        }

    def _meter_strip_images(self, width, count):
        """(lit, dim) PhotoImages of a whole bar, every slice lit or dim.

        Built once per bar size and shared by every leg of that size; a
        leg's own image is then patched from these a few rows at a time.
        """
        cache = self.__dict__.setdefault("_meter_strips", {})
        key = (width, count)

        if key not in cache:
            lit, dim = self._meter_palette(count)
            images = []

            for colors in (lit, dim):
                image = tk.PhotoImage(
                    master=self.master, width=width,
                    height=count * self.METER_SLICE_H
                )
                # Top row first, so the loudest slice comes first.
                rows = []
                for index in reversed(range(count)):
                    row = "{" + " ".join([colors[index]] * width) + "}"
                    rows.extend([row] * self.METER_SLICE_H)
                image.put(" ".join(rows))
                images.append(image)

            cache[key] = tuple(images)

        return cache[key]

    def _build_meter_slices(self, channel, meter, legs):
        # One image per leg rather than a canvas rectangle per slice.
        # refresh_meters() copies in just the rows the level crossed from
        # the shared lit/dim strips: one Tk call per change, and a canvas
        # with two items instead of hundreds for Tk to scan on every
        # redraw - which, across a full bank at 30fps, was over half of
        # each frame.
        count = self.level_length // self.METER_SLICE_H
        spans = self._meter_leg_spans(legs)
        top = self.level_length - count * self.METER_SLICE_H

        for leg in legs:
            x0, x1 = spans[leg]
            width = x1 - x0
            _lit, dim = self._meter_strip_images(width, count)
            image = tk.PhotoImage(
                master=self.master, width=width,
                height=count * self.METER_SLICE_H
            )
            image.tk.call(image, "copy", dim)
            meter.create_image(x0, top, image=image, anchor="nw")

            self.meter_images[(channel, leg)] = (image, count, width)
            self.meter_leg_spans[(channel, leg)] = (x0, x1)
            self.meter_lit[(channel, leg)] = 0
            self.meter_peak_items[(channel, leg)] = meter.create_line(
                x0, 0, x1, 0,
                fill=self.METER_PEAK_COLOR, state="hidden"
            )
            self.meter_peak_drawn[(channel, leg)] = None

    def _apply_meter(self, channel, leg, level_db, peak_db):
        meter = self.channel_meters.get(channel)
        bar = self.meter_images.get((channel, leg))

        if meter is None or bar is None:
            return

        image, count, width = bar
        lit = round(self._meter_fraction(level_db) * count)
        previous = self.meter_lit.get((channel, leg), 0)

        if lit != previous:
            # Only the crossed band changes: copy those rows in from the
            # lit strip on the way up, or the dim one on the way down.
            low, high = min(lit, previous), max(lit, previous)
            lit_strip, dim_strip = self._meter_strip_images(width, count)
            height = count * self.METER_SLICE_H
            y0 = height - high * self.METER_SLICE_H
            y1 = height - low * self.METER_SLICE_H
            image.tk.call(
                image, "copy", lit_strip if lit > previous else dim_strip,
                "-from", 0, y0, width, y1, "-to", 0, y0
            )

            self.meter_lit[(channel, leg)] = lit

        peak_item = self.meter_peak_items.get((channel, leg))

        if peak_item is not None:
            if peak_db is None or peak_db <= self.METER_FLOOR_DB:
                drawn = None
            else:
                # Whole pixels, so a peak drifting by a fraction of one
                # does not count as a change.
                drawn = round(self.level_length - self._meter_fraction(peak_db)
                              * self.level_length)

            # Touched only when the line actually moves: any coords or
            # itemconfig call, even a no-op one, makes Tk repaint that
            # canvas, and this runs for every leg about 30 times a second
            # - with nothing changed that kept every meter repainting,
            # which on Windows is what made the whole window lag.
            if drawn != self.meter_peak_drawn.get((channel, leg), "unset"):
                self.meter_peak_drawn[(channel, leg)] = drawn

                if drawn is None:
                    meter.itemconfig(peak_item, state="hidden")
                else:
                    x0, x1 = self.meter_leg_spans[(channel, leg)]
                    meter.coords(peak_item, x0, drawn, x1, drawn)
                    meter.itemconfig(peak_item, state="normal")

    def refresh_meters(self):
        now = time.monotonic()
        elapsed = min(0.25, now - self.meter_ticked_at)
        self.meter_ticked_at = now

        if self.worker is not None and not self.meters_paused:
            levels = self.worker.meter_levels
            seqs = self.worker.meter_seq
            rise_decay = math.exp(-elapsed / self.METER_RISE_TAU_SECONDS)
            rise_floor = self.METER_RISE_MIN_DB_PER_SEC * elapsed
            release = self.METER_RELEASE_DB_PER_SEC * elapsed
            peak_fall = self.METER_PEAK_FALL_DB_PER_SEC * elapsed

            # Each leg animates on its own: a stereo channel's two bars
            # are driven by two independent subscriptions and must be
            # free to sit at different levels.
            for channel, legs in self.channel_legs.items():
                for leg in legs:
                    self._advance_meter(
                        channel, leg, levels, seqs, now,
                        rise_decay, rise_floor, release, peak_fall
                    )

        self.master.after(self.METER_REFRESH_MS, self.refresh_meters)

    def _advance_meter(self, channel, leg, levels, seqs, now,
                       rise_decay, rise_floor, release, peak_fall):
        """Step one bar's ballistics by a frame and redraw it.

        Called once per leg, so a stereo strip's two bars rise, release
        and hold their peaks entirely independently of each other.
        """
        key = (channel, leg)
        shown = self.meter_shown.get(key, self.METER_FLOOR_DB)
        target = self.meter_target.get(key, self.METER_FLOOR_DB)
        seq = seqs.get(key, 0)

        # A packet only carries slots that actually changed, so a bumped
        # seq - not a changed value - is what marks a fresh sample. Arm
        # the rise on arrival; a sample at or below where the bar already
        # sits arms nothing and simply lets the release carry on through
        # it.
        #
        # The corollary: a signal steady enough to stay inside one 3 dB
        # wire step sends nothing, and the bar releases away under it.
        # Real programme material moves the RMS field on roughly every
        # other frame so it never gets far, but a held test tone will
        # visibly sag.
        if seq != self.meter_seen_seq.get(key):
            self.meter_seen_seq[key] = seq
            peak_db, rms_db = levels.get(key, (None, None))

            # The console reports peak and RMS independently and either
            # may be at its floor sentinel, so drive the bar from
            # whichever is actually present.
            target = max(
                rms_db if rms_db is not None else self.METER_FLOOR_DB,
                peak_db if peak_db is not None else self.METER_FLOOR_DB,
            )
            self.meter_target[key] = target
            self.meter_rising[key] = target > shown

        if self.meter_rising.get(key):
            # Ease up to the sample, never overshooting it. Once it is
            # reached the push is spent: the bar releases from there
            # until the next packet lifts it again.
            eased = target + (shown - target) * rise_decay
            shown = min(target, max(eased, shown + rise_floor))

            if shown >= target:
                self.meter_rising[key] = False
        else:
            shown = max(self.METER_FLOOR_DB, shown - release)

        self.meter_shown[key] = shown

        held = self.meter_peak.get(key, self.METER_FLOOR_DB)

        # Tracked against the incoming target rather than the animated
        # bar, so a brief transient still marks its true peak even when
        # the bar is still sliding up to it.
        if target >= held:
            held = target
            self.meter_peak_at[key] = now
        elif now - self.meter_peak_at.get(key, now) > \
                self.METER_PEAK_HOLD_SECONDS:
            held = max(shown, held - peak_fall)

        self.meter_peak[key] = held

        self._apply_meter(channel, leg, shown, held)

    def current_aux(self):
        index = self.aux_combo.current()

        if index < 0:
            return None

        return self.aux_list[index][0]

    def on_aux_selected(self, event=None):
        aux = self.current_aux()

        if aux is None or self.worker is None or not self.worker.is_alive():
            return

        # A mono bus sums its sends to one leg, so send_pan does nothing
        # on it - the control comes off the strip and its value is never
        # asked for, which also keeps a bank's worth of dead queries off
        # the wire on every aux change.
        stereo = self.worker.aux_is_stereo(aux)
        self._show_pan_sliders(stereo)

        for channel in self.channels:
            self.command_queue.put(
                f"/Input_Channels/{channel}/Aux_Send/{aux}/send_level/?"
            )

            # Mute is per-aux as well, so it is read here rather than in
            # a pass of its own - changing aux has to re-read it for the
            # same reason level and pan do.
            self.command_queue.put(
                f"/Input_Channels/{channel}/Aux_Send/{aux}/send_on/?"
            )

            if stereo:
                self.command_queue.put(
                    f"/Input_Channels/{channel}/Aux_Send/{aux}/send_pan/?"
                )

    def _show_pan_sliders(self, shown):
        for channel, pan_slider in self.pan_sliders.items():
            # winfo_manager() is "" while unpacked and "pack" once packed,
            # so it answers "is this on screen" without tracking a
            # parallel flag that could drift out of step with Tk.
            if bool(pan_slider.winfo_manager()) == shown:
                continue

            if shown:
                # Packing appends to the end of the column, so without an
                # explicit anchor a re-shown slider would reappear below
                # the Mute button instead of above it.
                pan_slider.pack(
                    before=self.mute_buttons[channel].canvas,
                    pady=(self.STRIP_PAN_PAD, 0)
                )
            else:
                pan_slider.pack_forget()

        # Showing or hiding the pan slider changes how much of a strip is
        # chrome, so the faders get the freed height (or give it back).
        self._fit_level_length(self.canvas.winfo_height())

    def on_slider_change(self, channel, value):
        if self.suppress_send:
            return

        aux = self.current_aux()

        if aux is None or self.worker is None or not self.worker.is_alive():
            return

        db = round(self._fraction_to_db(float(value)), 2)

        self.command_queue.put(
            f"/Input_Channels/{channel}/Aux_Send/{aux}/send_level {db}"
        )

    def on_slider_release(self, channel):
        self.dragging.discard(channel)
        self.drag_released_at[channel] = time.monotonic()

    def on_pan_change(self, channel, value):
        if self.suppress_send:
            return

        aux = self.current_aux()

        if aux is None or self.worker is None or not self.worker.is_alive():
            return

        ui_pan = round(float(value), 2)
        wire_pan = self._ui_pan_to_wire(ui_pan)

        self.command_queue.put(
            f"/Input_Channels/{channel}/Aux_Send/{aux}/send_pan {wire_pan}"
        )

    def on_pan_release(self, channel):
        self.pan_dragging.discard(channel)
        self.pan_drag_released_at[channel] = time.monotonic()

    def on_pan_double_click(self, channel):
        pan_slider = self.pan_sliders.get(channel)

        if pan_slider is None:
            return

        # .set() triggers the slider's own command callback (on_pan_change),
        # which sends the corresponding OSC command - no need to send here too.
        pan_slider.set(0.0)

    def _is_muted(self, channel):
        """Whether this channel is out of the selected aux's mix.

        Read from the cache rather than from the Mute button, which used
        to carry the state in its own label. Absent from the cache - the
        console has not reported this send yet - reads as unmuted, the
        same assumption the remote server makes.
        """
        aux = self.current_aux()

        if aux is None or self.worker is None:
            return False

        key = f"/Input_Channels/{channel}/Aux_Send/{aux}/send_on"

        if key not in self.worker.cache:
            return False

        return not bool(self.worker.cache[key][0])

    # send_on is the inverse of mute: 0.0 drops the channel out of the
    # selected aux's mix, 1.0 puts it back. Deliberately not the
    # console-wide /Input_Channels/{n}/mute this used to write, which cut
    # the source at the head - out of the engineer's mix, out of every
    # other operator's, and off the desk. The phone app has always muted
    # per-aux (see RemoteServer._set_mute); this is the desktop matching
    # it, so a Mute pressed here and one pressed on a phone watching the
    # same aux now mean the same thing.
    def on_mute_toggle(self, channel):
        if self.worker is None or not self.worker.is_alive():
            return

        aux = self.current_aux()

        if aux is None:
            return

        send_on = 1.0 if self._is_muted(channel) else 0.0
        self.command_queue.put(
            f"/Input_Channels/{channel}/Aux_Send/{aux}/send_on {send_on}"
        )

    def refresh_faders(self):
        """Follow the console's fader and pan values on the meter's beat.

        Split out of refresh_levels, whose 150ms tick is fine for mute
        colours and bank buttons but made a fader moved on the desk or a
        phone step across the screen at under 7 frames a second. Cheap
        enough to run every frame: a dict lookup per strip, and
        RoundSlider only touches its canvas when the thumb moves a pixel.
        """
        if self.worker is not None and not self.meters_paused:
            aux = self.current_aux()

            if aux is not None:
                self._sync_faders(aux)

        self.master.after(self.FADER_REFRESH_MS, self.refresh_faders)

    def _sync_faders(self, aux):
        for channel, slider in self.sliders.items():
            if channel in self.dragging:
                continue

            released_at = self.drag_released_at.get(channel)
            if released_at is not None and \
                    time.monotonic() - released_at < self.DRAG_GRACE_SECONDS:
                continue

            key = f"/Input_Channels/{channel}/Aux_Send/{aux}/send_level"

            if key not in self.worker.cache:
                continue

            level = round(self.worker.cache[key][0], 2)
            current_level = self._fraction_to_db(slider.get())

            if abs(current_level - level) > self.LEVEL_EPSILON:
                self.suppress_send = True
                slider.set(self._db_to_fraction(level))
                self.suppress_send = False

        for channel, pan_slider in self.pan_sliders.items():
            if channel in self.pan_dragging:
                continue

            released_at = self.pan_drag_released_at.get(channel)
            if released_at is not None and \
                    time.monotonic() - released_at < self.DRAG_GRACE_SECONDS:
                continue

            key = f"/Input_Channels/{channel}/Aux_Send/{aux}/send_pan"

            if key not in self.worker.cache:
                continue

            wire_pan = round(self.worker.cache[key][0], 2)
            ui_pan = self._wire_pan_to_ui(wire_pan)
            current_pan = round(float(pan_slider.get()), 2)

            if abs(current_pan - ui_pan) > self.LEVEL_EPSILON:
                self.suppress_send = True
                pan_slider.set(ui_pan)
                self.suppress_send = False

    def refresh_levels(self):
        if self.worker is not None:
            for channel, button in self.mute_buttons.items():
                bg, fg = self._mute_button_colors(
                    channel, self._is_muted(channel)
                )
                # No text= : the label stays "MUTE" and the fill carries
                # the whole of the state.
                button.config(bg=bg, fg=fg)

            self.build_bank_buttons()
            self._open_default_bank()
            self._resync_after_snapshot()

        self.master.after(self.REFRESH_MS, self.refresh_levels)


class MainWindow:

    # How long to wait before automatically retrying a connection that
    # dropped on its own (mixer power loss, network blip, ...) rather
    # than one the user explicitly disconnected.
    RECONNECT_DELAY_SECONDS = 5

    # Shown in both adapter dropdowns for "don't pin this to a card".
    # Stored as an empty string, which is what every binding site reads
    # as "let the OS decide" - all adapters for listening, the routing
    # table for sending.
    NIC_AUTOMATIC = "Automatic (all adapters)"

    # What phones are told while CLMix is in DiGiCo App mode - on the
    # way out if connected, and on every login attempt until it ends.
    DIGICO_MODE_MESSAGE = "CLMix is in DiGiCo App mode"

    # Phases in which something is still in progress: the spinner turns,
    # the status line repaints every tick, and the connect button offers
    # "Disconnect". One definition so those three can never disagree.
    BUSY_PHASES = ("connecting", "loading", "reconnecting")

    # Spinner/countdown repaint rate. Fast enough that the arc reads as
    # motion rather than a stutter, slow enough to be free next to the
    # 33ms meter repaint already running.
    STATUS_TICK_MS = 80

    # How far the spinner arc sweeps, and how far it advances per tick.
    SPINNER_EXTENT = 100
    SPINNER_STEP_DEGREES = 24

    def __init__(self):

        # className is what X11 reports as the window's WM_CLASS, and a
        # Linux desktop matches *that* against an installed .desktop file
        # to decide what to show in the dock and the app switcher. Left at
        # tkinter's default the window announces itself as "Tk", matches
        # nothing, and gets a placeholder icon no matter what iconphoto
        # below says - a Wayland compositor never reads _NET_WM_ICON for
        # an XWayland window.
        #
        # Tk normalizes the name it is given, so this arrives as the class
        # "Clmix" rather than "CLMix". packaging/linux/clmix.desktop's
        # StartupWMClass has to match that spelling exactly, so don't
        # change one without the other.
        self.root = tk.Tk(className=WM_CLASS_NAME)
        # Exceptions in button commands and after() jobs reach the log -
        # Tk otherwise prints them to a stderr the windowed build lacks.
        install_crash_logging(self.root)
        self.root.title("CLMix")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")

        # The startup size is also the floor - see _fit_window_size, which
        # raises both once the sidebar exists to be measured.
        self.root.minsize(WINDOW_WIDTH, WINDOW_HEIGHT)

        # Keep a reference on root itself - iconphoto doesn't retain the
        # PhotoImage, so a local-only reference gets garbage collected and
        # the icon silently reverts to the Tk default. Still worth setting
        # on top of the .desktop match above: it is what X11 desktops (and
        # the window's own title bar, on the ones that draw an icon there)
        # actually use.
        self.root.icon_image = tk.PhotoImage(data=ICON_PNG_BASE64)
        self.root.iconphoto(True, self.root.icon_image)

        self.worker = None
        self.about_window = None
        self.access_panel = None
        self.aux_visibility_panel = None
        self.backup_window = None
        self.show_backup_window = None
        self.copy_to_window = None
        self.logs_window = None
        self.analyzer_window = None
        self.presets_window = None
        self.phones_window = None
        self.remote_server = None

        # DiGiCo App Capture - see services/digico_bridge.py. Runs only
        # while connected with the setting on; _capture_error keeps the
        # reason the last start failed on screen until the next attempt.
        self.capture_bridge = None
        self._capture_error = None
        self._capture_status_shown = None

        # Bitfocus Companion bridge - see services/companion_bridge.py.
        # Runs whenever its switch is on, connected to the console or not;
        # _companion_error is why the last start failed, if it did.
        self.companion_bridge = None
        self.companion_panel = None
        self._companion_error = None

        self._user_disconnected = True
        self._reconnect_job = None

        # Everything the status line renders from. _status_phase is the
        # single source of truth for both the label and the connect
        # button, so the two can never disagree about whether something
        # is still in progress:
        #   idle         nothing running - the only phase showing "Connect"
        #   connecting   socket opening
        #   loading      pulling parameters (worker.loading_stage says which)
        #   ready        loaded
        #   reconnecting waiting out RECONNECT_DELAY_SECONDS after a drop
        self._status_phase = "idle"
        self._failure_reason = None
        self._reconnect_at = None
        self._spinner_angle = 0
        # Whether this attempt ever finished loading, which is what
        # separates "could not reach the mixer" from "the mixer went away".
        self._was_loaded = False
        # A resync in progress - see on_sync_button.
        self._resyncing = False

        # Last check_for_update() result, from the startup check below or
        # from the About window's own Check button. Held here rather than
        # in AboutWindow because that window is built and destroyed on
        # demand, and this survives it.
        self.latest_update = None

        self.command_queue = WakingQueue()
        self.message_queue = queue.Queue()

        # Open SOS windows by account, so a repeat SOS updates the one
        # already up - see show_sos.
        self.sos_windows = {}

        # The chat every phone shares with the desk - here rather than in
        # RemoteServer so it survives a reconnect. The window is built
        # only while open; chat_seen_id is the newest message the
        # operator has had in front of them, for the sidebar's count.
        self.chat_log = ChatLog()
        self.chat_window = None
        self.chat_seen_id = 0
        # The newest message a ChatToast has been raised for - separate
        # from chat_seen_id, which only the Chat window moves.
        self.chat_notified_id = 0
        self.chat_toast = None
        self._chat_badge_shown = None

        self.settings = self.load_settings()

        # Voice to Text - see services/voice_to_text.py. Runs whether or
        # not the console is connected; what it hears goes into the chat.
        self.voice_engine = voice_to_text.VoiceEngine(on_text=self._on_voice_text)
        self.voice_engine.mark = self.voice_mark
        # The snapshot the console last recalled, for its speech model.
        # Kept through a disconnect: nothing has been recalled since, so
        # the model stays as it was.
        self._voice_snapshot = None
        # The input device of a Settings mic test while one runs - see
        # set_voice_test. It stands in for the interface setup until
        # stopped.
        self._voice_test_device = None
        self.voice_live_window = None
        # Live Text in a web browser - see services/live_text_web.py and
        # _apply_live_web. The feed is filled from process_messages.
        self.live_feed = live_text_web.LiveTextFeed(
            self.voice_engine, get_speaker=self.voice_speaker,
            mark=self.voice_mark
        )
        self.live_web_server = None
        self.live_web_error = None
        self.live_web_panel = None

        self.user_store = UserStore()
        self.preset_store = PresetStore()
        self.backup_store = BackupStore(backups_dir=self.settings.get("backup_dir"))

        self._palette_recolor_hooked = False
        self.apply_theme()
        self.build_ui()
        self._fit_window_size()
        self._apply_companion()
        self._apply_voice()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        # Escape backs out of a page the same as the sidebar's Back, and
        # so does a mouse's side back button, wherever the pointer is in
        # the window. Bound on the root, whose tag every widget in it
        # carries, so a click on any of them reaches it.
        self.root.bind("<Escape>", lambda event: self.close_page())
        self.root.bind(
            "<ButtonPress>",
            lambda event: self.close_page() if is_mouse_back_button(event)
            else None
        )

        # Now, not during the update itself: this is the one moment the
        # installer downloaded last time is guaranteed not to be running,
        # since the app it installed is the one doing the clearing.
        updater.sweep_download_dir()

        self._apply_live_web()

        self.root.after(100, self.process_messages)
        self.root.after(self.STATUS_TICK_MS, self._tick_status)
        self.root.after(CONNECT_ON_LAUNCH_MS, self._connect_on_launch)
        self.root.after(STARTUP_UPDATE_CHECK_MS, self._start_update_check)

    # Sidebar width in pixels. Fixed rather than sized to its contents so
    # the "update available" relabel of About can't make the whole mixer
    # area jump sideways.
    SIDEBAR_WIDTH = 170

    # The About entry's label while a newer release is waiting.
    ABOUT_UPDATE_LABEL = "About  •  Update"

    def build_sidebar(self, parent):
        """The column down the left edge.

        Replaces what used to be the menu bar and the control bar above
        the mixer. From the top: Connect, then the pages; Backup, About
        and the light/dark switch are pinned to the bottom so they stay
        put however many pages get added above.
        """
        # Fixed size, with its two panels placed inside it rather than
        # packed, so they can slide past each other - the menu below, and
        # the Back panel shown while a page is open (build_back_panel).
        self.sidebar = ttk.Frame(parent, width=self.SIDEBAR_WIDTH)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.sidebar_separator = ttk.Separator(parent, orient="vertical")
        self.sidebar_separator.pack(side="left", fill="y")

        self._configure_sidebar_styles()

        self.sidebar_menu = sidebar = ttk.Frame(self.sidebar, padding=(8, 10))
        sidebar.place(x=0, y=0, relwidth=1, relheight=1)

        self.build_back_panel()

        def entry(text, command, side="top"):
            button = ttk.Button(
                sidebar, text=text, style="Sidebar.Toolbutton",
                command=command
            )
            button.pack(side=side, fill="x", pady=1)
            return button

        def divider(side="top"):
            ttk.Separator(sidebar).pack(side=side, fill="x", pady=6)

        connect_row = ttk.Frame(sidebar)
        connect_row.pack(fill="x", pady=(0, 6))

        self.connect_btn = ttk.Button(
            connect_row, text="Connect", style="Accent.TButton",
            command=self.on_connect_button
        )
        self.connect_btn.pack(side="left", fill="x", expand=True)

        # Beside Disconnect, only while connected - see on_sync_button.
        # A glyph rather than an image, like the tick boxes elsewhere: no
        # asset, and it follows the theme's text color.
        self.sync_btn = ttk.Button(
            connect_row, text="\u21bb", width=3, style="Sync.TButton",
            command=self.on_sync_button
        )

        entry("Presets", self.open_presets_window)
        # Relabelled with an unread count - see _refresh_chat.
        self.chat_button = entry("Chat", self.open_chat_window)
        # Voice to Text as it is heard - see ui/voice_live_window.py.
        entry("Live Text", self.open_voice_live)
        divider()
        entry("Settings", self.open_settings_window)
        entry("Accounts", self.open_accounts_window)
        divider()
        entry("Mixer Backup", self.open_show_backup_window)
        entry("Copy To…", self.open_copy_to_window)

        # Packed bottom-up, so in reverse of how they read on screen.
        # Kept so the startup update check can relabel it.
        self.about_button = entry("About", self.open_about_window, side="bottom")
        entry("Backup", self.open_backup_window, side="bottom")
        entry("Analyzer", self.open_analyzer_window, side="bottom")

    def build_back_panel(self):
        """What the sidebar shows while a page is open: the way back to
        the mixer, the name of the page being looked at, and the page's
        own sections if it has any. Parked off the sidebar's right edge
        until _slide brings it in."""
        # No right padding: the section tabs below run to the sidebar's
        # edge so the selected one can join the page. Everything else
        # keeps the usual margin with its own padx.
        self.sidebar_back = panel = ttk.Frame(
            self.sidebar, padding=(8, 10, 0, 10)
        )

        ttk.Button(
            panel, text="\u2190  Back", style="Accent.TButton",
            command=self.close_page
        ).pack(fill="x", padx=(0, 8), pady=(0, 10))

        self.page_title_label = ttk.Label(
            panel, text="", font=("TkDefaultFont", 11, "bold"),
            padding=(4, 0)
        )
        self.page_title_label.pack(fill="x", padx=(0, 8))

        # The open page's sections, drawn by _draw_sections. A canvas
        # rather than buttons: the selected one is a tab outline open on
        # its right, which no ttk button can be drawn as.
        self.sections_canvas = tk.Canvas(
            panel, highlightthickness=0, borderwidth=0, height=0,
            bg=panel_bg(panel), cursor="hand2"
        )
        self.sections_canvas.pack(fill="x", pady=(8, 0))
        self.sections_canvas.bind("<Button-1>", self._on_section_click)
        # The tab's top and bottom lines run to the canvas's right edge,
        # which is only known once it is laid out.
        self.sections_canvas.bind(
            "<Configure>", lambda event: self._draw_sections()
        )

        # Covers the stretch of the sidebar's separator beside the
        # selected tab, which is what makes the tab open into the page.
        # A child of the root, placed over the separator - see
        # _place_tab_gap.
        self.tab_gap = tk.Frame(self.root, bg=panel_bg(self.root))

        self._sections = []
        self._selected_section = None
        self._section_status = None
        self._section_states = {}

        self._place_sidebar_panels(0)

    # Height of one section row in the sidebar, and the radius of the
    # selected tab's corners.
    SECTION_ROW_HEIGHT = 34
    SECTION_TAB_RADIUS = 6

    # A group heading among the sections - shorter than a row, with a
    # little extra space above it to set the group apart.
    SECTION_HEADING_HEIGHT = 30

    # The soft shadow around the selected tab: how strongly each 1px ring
    # outward from the outline is darkened toward black, nearest first.
    # Light needs far less than dark to read as the same depth.
    SECTION_SHADOW = (0.45, 0.25, 0.1)

    def _show_page_sections(self, sections, status=None):
        """List a page's sections under its title in the Back panel.

        status, if given, is called with a section's label and returns
        "ok" (a green tick), "fail" (a red cross) or None (no badge) - for
        sections that stand for a connection. Polled on the status tick,
        see _poll_section_status.

        sections is [(label, select)] - select shows that section and is
        handed the label. A select of None makes the entry a group
        heading over the sections after it, not something to click.
        Empty for a page with none. The first section is the one shown
        on opening.
        """
        self._sections = list(sections)
        self._selected_section = None
        self._section_status = status
        self._section_states = self._read_section_states()
        rows = self._section_rows()
        # Room above the first row and below the last for the shadow.
        self.sections_canvas.configure(
            height=(rows[-1][1] if rows else 0) + self._shadow_size()
        )

        first = next(
            ((label, select) for label, select in self._sections
             if select is not None), None
        )

        if first is not None:
            label, select = first
            select(label)
        else:
            self._draw_sections()

    def _section_rows(self):
        """(top, bottom, label, select) for each entry in _sections,
        bottom exclusive - headings are shorter than sections."""
        rows = []
        top = self._shadow_size()

        for label, select in self._sections:
            height = (self.SECTION_ROW_HEIGHT if select is not None
                      else self.SECTION_HEADING_HEIGHT)
            rows.append((top, top + height, label, select))
            top += height

        return rows

    def _read_section_states(self):
        status = self._section_status
        if status is None:
            return {}
        return {label: status(label) for label, select in self._sections
                if select is not None}

    def _poll_section_status(self):
        """Redraws the section list when a badge has changed - a
        connection made or lost while its page is open."""
        # getattr: the status tick may start before the sidebar is built.
        if getattr(self, "_page", None) is None or \
                getattr(self, "_section_status", None) is None:
            return

        states = self._read_section_states()
        if states != self._section_states:
            self._section_states = states
            self._draw_sections()

    # Badge beside a connection's section: radius, gap from the right
    # edge, and fill for each state.
    SECTION_BADGE_RADIUS = 7
    SECTION_BADGE_MARGIN = 14
    SECTION_BADGE_COLORS = {"ok": "#2ea043", "fail": "#d73a49"}

    def _draw_section_badge(self, state, right, middle):
        """A green circle with a tick, or a red one with a cross."""
        canvas = self.sections_canvas
        r = self.SECTION_BADGE_RADIUS
        x = right - self.SECTION_BADGE_MARGIN - r
        y = middle

        canvas.create_oval(x - r, y - r, x + r, y + r,
                           fill=self.SECTION_BADGE_COLORS[state], outline="")

        if state == "ok":
            canvas.create_line(x - 3.5, y + 0.5, x - 1, y + 3, x + 4, y - 3,
                               fill="#ffffff", width=2, capstyle="round",
                               joinstyle="round")
        else:
            d = 3
            for dx in (-d, d):
                canvas.create_line(x - dx, y - d, x + dx, y + d,
                                   fill="#ffffff", width=2, capstyle="round")

    def _mark_section(self, label):
        """Show which of the open page's sections is on screen."""
        self._selected_section = label
        self._draw_sections()

    def _shadow_size(self):
        return len(self.SECTION_SHADOW)

    def _on_section_click(self, event):
        for top, bottom, label, select in self._section_rows():
            if top <= event.y < bottom:
                if select is not None and label != self._selected_section:
                    select(label)
                return

    def _separator_color(self):
        # sv_ttk draws separators from a one-colour image rather than a
        # style colour, so the colour is read off the image itself.
        image = self.root.tk.eval("set ttk::theme::sv_dark::I(sep)")
        red, green, blue = (
            int(part) for part in self.root.tk.eval(f"{image} get 0 0").split()
        )
        return f"#{red:02x}{green:02x}{blue:02x}"

    def _draw_sections(self):
        """Draw the section rows, the selected one as a tab.

        The tab is an outline in the separator's colour - across the top,
        down the left with rounded corners, back along the bottom - left
        open on the right where it meets the page, with a soft shadow
        just outside it to lift it off the sidebar. Every label is the
        same colour; the tab alone marks the selection.
        """
        canvas = self.sections_canvas
        canvas.delete("all")
        background = panel_bg(canvas)
        canvas.configure(bg=background)

        shadow = self._shadow_size()
        right = canvas.winfo_width()
        font = ttk.Style().lookup("TLabel", "font") or "TkDefaultFont"

        for top, row_end, label, select in self._section_rows():
            if select is None:
                # A group heading: small, dimmed, sitting low in its row
                # so it reads with the sections below it.
                canvas.create_text(
                    shadow + 8, row_end - 6, text=label.upper(),
                    anchor="sw",
                    fill=_blend_hex(panel_fg(canvas), background, 0.45),
                    font=("TkDefaultFont", 8, "bold")
                )
                continue

            row = row_end - top
            # Inset by one so the bottom edge stays inside its row.
            bottom = row_end - 1

            if label == self._selected_section:
                # Outermost ring first, so each nearer one draws over it.
                strengths = self.SECTION_SHADOW
                for ring in range(len(strengths), 0, -1):
                    self._draw_tab_outline(
                        shadow, top, bottom, right, ring,
                        _blend_hex(background, "#000000", strengths[ring - 1])
                    )

                self._draw_tab_outline(
                    shadow, top, bottom, right, 0, self._separator_color()
                )

            canvas.create_text(
                shadow + 14, top + row // 2, text=label, anchor="w",
                fill=panel_fg(canvas), font=font
            )

            state = self._section_states.get(label)
            if state in self.SECTION_BADGE_COLORS:
                self._draw_section_badge(state, right, top + row // 2)

        self._place_tab_gap()

    def _draw_tab_outline(self, left, top, bottom, right, grow, color):
        """One tab outline, grown outward by grow pixels on its top, left
        and bottom - the outline itself at 0, shadow rings beyond it. The
        corners grow with it, so every ring stays parallel to the edge."""
        canvas = self.sections_canvas
        radius = self.SECTION_TAB_RADIUS + grow
        left -= grow
        top -= grow
        bottom += grow
        diameter = 2 * radius

        canvas.create_line(right, top, left + radius, top, fill=color)
        canvas.create_arc(
            left, top, left + diameter, top + diameter,
            start=90, extent=90, style="arc", outline=color
        )
        canvas.create_line(left, top + radius, left, bottom - radius,
                           fill=color)
        canvas.create_arc(
            left, bottom - diameter, left + diameter, bottom,
            start=180, extent=90, style="arc", outline=color
        )
        canvas.create_line(left + radius, bottom, right, bottom, fill=color)

    def _place_tab_gap(self):
        """Open the sidebar's separator beside the selected tab, or close
        it again. Only while the Back panel is fully in: mid-slide the tab
        is somewhere else, and the gap would be a hole in the line."""
        row_top = next(
            (top for top, _bottom, label, select in self._section_rows()
             if select is not None and label == self._selected_section),
            None
        )

        if row_top is None or self._page is None or \
                self._slide_job is not None:
            self.tab_gap.place_forget()
            return

        separator = self.sidebar_separator
        top = (self.sections_canvas.winfo_rooty() - self.root.winfo_rooty()
               + row_top)

        # Between the tab's top and bottom lines, so both still meet the
        # separator and the outline reads as one continuous stroke.
        self.tab_gap.configure(bg=panel_bg(self.root))
        self.tab_gap.place(
            x=separator.winfo_x(), y=top + 1,
            width=max(separator.winfo_width(), 1),
            height=self.SECTION_ROW_HEIGHT - 2
        )
        self.tab_gap.lift()

    def _set_snapshot_text(self, text):
        """Show text on the snapshot line, cut short with an ellipsis past
        SNAPSHOT_MAX_WIDTH - a long name must not crowd the info bar's
        counters off its right end."""
        label = self.snapshot_label
        # The theme's label font, which under sv_ttk is its own
        # SunValleyBodyFont rather than TkDefaultFont. Measured through
        # Tk directly: tkfont.nametofont() refuses a font that tkinter
        # itself didn't create.
        font = ttk.Style().lookup("TLabel", "font") or "TkDefaultFont"

        def measure(value):
            return int(label.tk.call("font", "measure", font, value))

        room = self.SNAPSHOT_MAX_WIDTH

        if measure(text) > room:
            while text and measure(text + "\u2026") > room:
                text = text[:-1]
            text = text.rstrip() + "\u2026"

        self.snapshot_label.config(text=text)

    # How wide the snapshot name may get in the info bar before it is
    # elided, and the status line _fit_window_size sizes the bar for - a
    # failure plus the retry countdown, the longest it routinely gets.
    SNAPSHOT_MAX_WIDTH = 200
    WIDEST_STATUS_TEXT = "Connection failed - trying again in 5s"

    def _fit_window_size(self):
        """Size the window, and its floor, to fit everything it shows: the
        sidebar, the info bar, and the biggest of the pages - so opening
        one never has to resize the window.

        The width is whatever the info bar needs with every part of it at
        its routine widest - the longest status line, a snapshot name at
        SNAPSHOT_MAX_WIDTH, the capture note showing - so nothing on it
        ever has to be clipped as the connection comes and goes. Laid out
        once that way to be measured, then put back.

        The channel strips stretch to fill whatever height the window has,
        and LEVEL_LENGTH is the shortest fader worth showing - so the
        window refuses to go under WINDOW_HEIGHT rather than squash them.
        The sidebar is a fixed column that cannot scroll, so it sets a
        floor of its own: measured rather than assumed, since its height
        follows the platform's font and display scaling. Growing is
        unrestricted either way.
        """
        self.status_label.config(text=self.WIDEST_STATUS_TEXT)
        self._set_snapshot_text("Snapshot: " + "W" * 40)
        self.capture_banner.pack(side="left")
        self.root.update_idletasks()

        width = self.info_bar.winfo_reqwidth()

        page_width, page_height = self._largest_page_size()
        # Everything that is not the page area: the sidebar and its
        # separator beside it, the info bar and its separator below.
        beside = self.SIDEBAR_WIDTH + self.sidebar_separator.winfo_reqwidth()
        below = (self.info_bar.winfo_reqheight()
                 + self.info_bar_separator.winfo_reqheight())
        width = max(width, beside + page_width)

        self._render_status()
        self._set_snapshot_text("Snapshot: --")
        self._refresh_capture_banner()

        # Nothing in the sidebar menu wraps or comes and goes, so what it
        # asks for at startup is what it will always need. The menu, not
        # the sidebar: that is a fixed frame its panels are placed in,
        # and asks for nothing of its own.
        height = max(
            WINDOW_HEIGHT,
            self.sidebar_menu.winfo_reqheight() + below,
            page_height + below,
        )
        # A small screen gets as much as it has; pages then fit as best
        # they can rather than the window opening off the bottom edge.
        height = min(
            height, self.root.winfo_screenheight() - self.SCREEN_HEIGHT_RESERVE
        )

        self.root.minsize(width, height)
        self.root.geometry(f"{width}x{height}")

    def _configure_sidebar_styles(self):
        # Re-run on every theme change: each sv_ttk theme is its own ttk
        # theme, and a style configured under one doesn't carry over.
        style = ttk.Style()
        self._use_flat_toolbutton(style, "Sidebar.Toolbutton")
        self._use_flat_toolbutton(style, "InfoBar.Toolbutton")
        style.configure("Sidebar.Toolbutton", anchor="w", padding=(10, 3))
        # Squeezed so the info bar stays a single text line tall.
        style.configure("InfoBar.Toolbutton", padding=(6, 0))
        # The resync glyph, big enough to read as an icon. Padding taken
        # off to match so it stays level with Disconnect beside it.
        style.configure("Sync.TButton", font=("TkDefaultFont", 13),
                        padding=(4, 0))

    # Bigger than any toolbutton gets, so the blank rest image is never
    # tiled - see _use_flat_toolbutton.
    FLAT_TOOLBUTTON_BLANK_SIZE = (600, 120)

    def _use_flat_toolbutton(self, style, name):
        """Point a Toolbutton style at a cheap-to-draw copy of its frame.

        sv_ttk draws a Toolbutton at rest with a 10x10 transparent sprite
        and a 4px border, so ttk tiles its 2x2 middle across the whole
        button - over a thousand alpha-blended image draws per button on
        every repaint. The sidebar's seven made each frame of the page
        slide cost ~100ms, which is the lag opening any page. This copy
        is identical in every other state (hover, pressed, focus all keep
        sv_ttk's own sprites, which tile only a few times), but rests on
        one blank image large enough never to tile. A blank photo has no
        visible pixels, so Tk draws nothing for it at all.
        """
        theme = style.theme_use()
        element = "Flat.Toolbutton.button"

        if element not in style.element_names():
            # The theme is "sun-valley-dark", but sv_ttk keeps its sprites
            # under the namespace ttk::theme::sv_dark.
            sprites = f"ttk::theme::sv_{theme.rsplit('-', 1)[-1]}::I"

            if not self.root.tk.call("array", "exists", sprites):
                return  # Not an sv_ttk theme - leave the stock look alone.

            if not hasattr(self, "_flat_toolbutton_blank"):
                width, height = self.FLAT_TOOLBUTTON_BLANK_SIZE
                self._flat_toolbutton_blank = tk.PhotoImage(
                    master=self.root, width=width, height=height
                )

            def sprite(key):
                return self.root.tk.call("set", f"{sprites}({key})")

            # Reaches into sv_ttk's own sprite names - written against
            # 2.6.1, which requirements.txt pins. Should a later release
            # rename one, the buttons keep sv_ttk's stock - slower - look
            # rather than the app failing to start.
            try:
                # An image element asks for its image's size, so without
                # this the blank would make every button 600x120. Pinned
                # to the size of the sprites it stands in for instead.
                hover = sprite("button-hover")
                natural = (self.root.tk.call("image", "width", hover),
                           self.root.tk.call("image", "height", hover))

                # The same state map as sv_ttk's own Toolbutton.button.
                self.root.tk.call(
                    "ttk::style", "element", "create", element, "image", [
                        self._flat_toolbutton_blank,
                        "disabled", sprite("button-dis"),
                        "pressed", sprite("button-pressed"),
                        "active focus", sprite("button-focus-hover"),
                        "active", sprite("button-hover"),
                        "focus", sprite("button-focus"),
                    ], "-border", 4, "-sticky", "nsew",
                    "-width", natural[0], "-height", natural[1]
                )
            except tk.TclError as ex:
                log("warning", f"Sidebar buttons left on sv_ttk's own look: {ex}")
                return

        style.layout(name, [
            (element, {"sticky": "nsew", "children": [
                ("Toolbutton.padding", {"sticky": "nsew", "children": [
                    ("Toolbutton.label", {"side": "left", "expand": 1}),
                ]}),
            ]}),
        ])

    # How often the info bar's phone and log counts repaint, and how often
    # the mixer's route is re-checked. Routes change rarely and asking
    # opens a socket, so that gets the slower of the two - the adapter
    # line still repaints at once after a connect or disconnect.
    INFO_BAR_TICK_MS = 1000
    INFO_BAR_NIC_EVERY_TICKS = 5

    def build_info_bar(self, parent):
        """The strip along the bottom of the window.

        Left: connection status, the current snapshot, and a note while a
        DiGiCo App Capture runs. Right: connected phones with the way into
        the Phone List, the log count with the way into the Logs window,
        and the adapters actually in use - which one talks to the DiGiCo
        and which one the phones come in on, so the address a phone needs
        is right there. The status line changes
        length all the time (loading stages, the retry countdown), so it
        sits where it grows into empty space rather than shoving the
        counters along with it.
        """
        self.info_bar = bar = ttk.Frame(parent, padding=(10, 1))
        bar.pack(side="bottom", fill="x")
        # side="bottom" stacks upward, so this lands on top of the bar.
        self.info_bar_separator = ttk.Separator(parent, orient="horizontal")
        self.info_bar_separator.pack(side="bottom", fill="x")

        def divider(container, side="left"):
            ttk.Separator(container, orient="vertical").pack(
                side=side, fill="y", padx=10, pady=3
            )

        # Right-hand group first: when the bar is too narrow, pack
        # squeezes whatever was packed last, and the counters matter more
        # than the end of a long status line. Packed from the right edge
        # inward, so in reverse of how it reads.
        self.nic_label = ttk.Label(bar, text="", anchor="e")
        self.nic_label.pack(side="right")

        divider(bar, side="right")

        ttk.Button(
            bar, text="View Logs", style="InfoBar.Toolbutton",
            command=self.open_logs_window
        ).pack(side="right", padx=(6, 0))

        self.logs_count_label = ttk.Label(bar, text="Logs: 0")
        self.logs_count_label.pack(side="right")

        divider(bar, side="right")

        ttk.Button(
            bar, text="List", style="InfoBar.Toolbutton",
            command=self.open_phones_window
        ).pack(side="right", padx=(6, 0))

        self.phones_count_label = ttk.Label(bar, text="Phones: 0")
        self.phones_count_label.pack(side="right")

        self.build_connection_status(bar)
        divider(bar)

        self.snapshot_label = ttk.Label(bar, text="Snapshot: --")
        self.snapshot_label.pack(side="left")

        # Shown only while a capture runs with CLMix still usable: the
        # blocking overlay is what says so in the locked mode, and
        # without it nothing else on this screen would. Its own frame,
        # so showing it again lands it back in the same place rather
        # than at the end of the row.
        capture_slot = ttk.Frame(bar)
        capture_slot.pack(side="left")
        self.capture_banner = ttk.Frame(capture_slot)
        divider(self.capture_banner)
        ttk.Label(
            self.capture_banner, text="DiGiCo App Capture running",
            foreground="#e5a33f"
        ).pack(side="left")

        self._info_bar_ticks = 0
        self._info_bar_nics_shown = None
        self._mixer_route_cache = None
        self._tick_info_bar()

    def build_connection_status(self, bar):
        """Connection light and status line, at the info bar's left end."""
        self.indicator = tk.Canvas(
            bar, width=16, height=16, highlightthickness=0,
            bg=panel_bg(bar)
        )
        self.indicator.pack(side="left")
        self.light = self.indicator.create_oval(2, 2, 14, 14, fill="red")

        # Same 16x16 cell as the status light, one shown at a time: a
        # solid dot when the state is settled, a rotating arc while
        # something is still in progress. Sharing the cell keeps the row
        # from reflowing every time the phase changes.
        self.spinner = self.indicator.create_arc(
            2, 2, 14, 14,
            start=0, extent=self.SPINNER_EXTENT, style="arc",
            outline="orange", width=2, state="hidden"
        )

        self.status_label = ttk.Label(
            bar, text="Disconnected", font=("TkDefaultFont", 10, "bold")
        )
        self.status_label.pack(side="left", padx=(6, 0))

    def _tick_info_bar(self):
        self.phones_count_label.config(
            text=f"Phones: {len(self.connected_phones())}"
        )
        self.logs_count_label.config(text=f"Logs: {log_store.count():,}")
        # No log_store.flush() here any more: the log's own writer thread
        # flushes every second, and flush() now waits for the disk - which
        # the Tk thread should never do.

        # Repainted only when an address changes: the mixer or server
        # comes or goes, or a phone joins on another adapter.
        in_use = self._adapters_in_use()

        if in_use != self._info_bar_nics_shown:
            self._info_bar_nics_shown = in_use
            self.nic_label.config(text=self._nic_summary(in_use))

        self._info_bar_ticks += 1
        self.root.after(self.INFO_BAR_TICK_MS, self._tick_info_bar)

    def _adapters_in_use(self):
        """(mixer ip, phone ips) the running connection is actually using.

        The mixer's is its chosen adapter, or on Automatic whichever card
        the routing table sends to the console by. The phones' is the
        server's chosen adapter, or on Automatic - where it listens on
        every card - the ones phones are connected in on, empty while
        none are. None for whichever side is not running.
        """
        mixer = None
        worker = self.worker

        if worker is not None and worker.is_alive():
            mixer = worker.bind_ip or self._mixer_route_ip(worker.mixer_ip)

        phones = None
        server = self.remote_server

        if server is not None:
            phones = (server.bind_ip,) if server.bind_ip else \
                tuple(sorted(server.local_addresses()))

        return mixer, phones

    def _mixer_route_ip(self, mixer_ip):
        # Cached per console address and refreshed on the slow tick: it
        # only changes with the routing table, and asking opens a socket.
        cached = self._mixer_route_cache

        if cached is None or cached[0] != mixer_ip or \
                self._info_bar_ticks % self.INFO_BAR_NIC_EVERY_TICKS == 0:
            cached = self._mixer_route_cache = (mixer_ip, source_ip_for(mixer_ip))

        return cached[1]

    def _nic_summary(self, in_use):
        mixer, phones = in_use

        if mixer is None:
            mixer_text = "not connected"
        else:
            mixer_text = mixer or "no route"

        if phones is None:
            phones_text = "server off"
        elif phones:
            phones_text = ", ".join(phones)
        else:
            phones_text = "all adapters"

        return f"DiGiCo: {mixer_text}   \u2022   Phones: {phones_text}"

    def build_ui(self):

        # First, so it spans the full width beneath the sidebar as well.
        self.build_info_bar(self.root)

        # Sidebar on the left, the mixer to its right.
        self.build_sidebar(self.root)

        content = ttk.Frame(self.root)
        content.pack(side="left", fill="both", expand=True)

        # No padding, and the section's own background: everything right
        # of the sidebar is the mixer section, edge to edge,
        # with the breathing room coming from channels_frame's own
        # padding inside it instead of a lighter margin around it.
        configure_section_styles(self.root)
        frame = ttk.Frame(content, style="Section.TFrame")
        frame.pack(fill="both", expand=True)

        self.aux_panel = AuxLevelsPanel(
            frame, self.command_queue, get_hidden_auxes=self.get_hidden_auxes
        )

        # After the panel, so it stacks above everything the panel built.
        self._build_digico_overlay(frame)

        # Pages slide in over the mixer - the aux and bank bar included -
        # and nothing else: the sidebar and the info bar stay put. A
        # sibling of the mixer section rather than a child, so it covers
        # the DiGiCo overlay too. Placed only while a page is up.
        self.page_host = ttk.Frame(content)

        self.build_persistent_pages()
        self._show_digico_overlay(bool(self.settings.get("digico_capture"))
                                  and not self._capture_allows_control())
        self._refresh_capture_banner()

    def build_persistent_pages(self):
        """The Settings and Accounts pages.

        Built once at startup and kept rather than created on demand, so
        the Settings entries exist before the first connect(). Accounts and
        Settings' AUX Setup section read mixer state, which is not
        available yet at startup - they are refreshed on the way in.

        Every other page is built when opened and destroyed when left,
        the way each was as a window of its own.
        """
        self.settings_page = ttk.Frame(self.page_host)
        self.accounts_page = ttk.Frame(self.page_host)

        # Settings' sections, one shown at a time - see
        # _show_settings_section.
        self.settings_sections = {
            "General": ttk.Frame(self.settings_page),
            "AUX Setup": ttk.Frame(self.settings_page),
            "DiGiCo": ttk.Frame(self.settings_page),
            "BitFocus": ttk.Frame(self.settings_page),
            "Voice to Text": ttk.Frame(self.settings_page),
        }

        # The sidebar groups these under headings - see
        # open_settings_window. Connections are how CLMix reaches the
        # console and the phones; Add-ins are the optional links to other
        # gear and software, kept apart from CLMix's own settings.
        self.settings_groups = (
            (None, ("General", "AUX Setup", "Voice to Text")),
            ("Connections", ("DiGiCo",)),
            ("Add-ins", ("BitFocus",)),
        )

        self.build_config_tab(self.settings_sections["General"])
        self.build_digico_section(self.settings_sections["DiGiCo"])

        self.voice_section = VoiceSection(
            self.settings_sections["Voice to Text"],
            get_config=lambda: self.settings["voice"],
            set_config=self._set_voice_config,
            get_snapshots=self._known_snapshot_names,
            get_users=lambda: [(name, self.user_store.display_name(name))
                               for name, _record in self.user_store.list_users()],
            engine=self.voice_engine,
            get_live_snapshot=self.voice_snapshot,
            set_test=self.set_voice_test,
            get_to_chat=lambda: bool(self.settings.get("voice_to_chat")),
            set_to_chat=self._set_voice_to_chat,
        )
        self.live_web_panel = LiveWebPanel(
            self.voice_section.frame,
            get_config=lambda: self.settings["live_web"],
            set_config=self._set_live_web_config,
            get_state=self._live_web_state,
        )

        self.access_panel = AccessPanel(
            self.accounts_page, self.user_store, lambda: self.worker,
            self.get_hidden_auxes,
            on_user_deleted=self.preset_store.forget_user
        )

        self.aux_visibility_panel = AuxPanel(
            self.settings_sections["AUX Setup"], self.settings,
            self.save_settings,
            lambda: self.worker, on_change=self.aux_panel.refresh_aux_list
        )

        self.companion_panel = CompanionPanel(
            self.settings_sections["BitFocus"], self.settings,
            self.save_settings,
            on_apply=lambda restart: self._apply_companion(restart),
            get_bridge=lambda: self.companion_bridge,
            get_error=lambda: self._companion_error,
            get_worker=lambda: self.worker,
        )

        # (title, frame, owner) for the page on screen, or None. owner is
        # the object behind a built-on-demand page, for its close hooks;
        # None for the persistent ones above, which are only hidden.
        self._page = None
        self._slide_job = None
        # Built pages kept after they are left, by title - see
        # _open_built_page.
        self._page_cache = {}

    # Page slide: total duration, and how many frames it aims to draw.
    # Paced by the clock, not by counting frames: each frame repaints
    # every widget it uncovers, which can take longer than the frame
    # interval, and counting 14 such frames stretched a 220ms slide past
    # half a second. Now a slow machine just draws fewer frames.
    SLIDE_MS = 220
    SLIDE_STEPS = 14

    # Space above and below a page shown as a card (fill=False).
    CARD_PAGE_MARGIN = 20

    # What _fit_window_size leaves of the screen's height for the title
    # bar and a taskbar - the window never opens taller than the rest.
    SCREEN_HEIGHT_RESERVE = 80

    def _built_pages(self):
        """The pages built when opened and destroyed when left.

        title -> (build, fill, attribute). build makes the page's owner
        inside the host it is given; fill is as for _open_page; the owner
        is kept on self under attribute while it is open, for whatever
        else needs to reach it (theme changes, a restored backup, the
        update check). Shared by the openers and _fit_window_size, which
        builds each one once to measure it.
        """
        return {
            "Presets": (
                lambda host: PresetsWindow(
                    host, self.preset_store, self.user_store,
                    aux_name_for=self._console_aux_name
                ),
                True, "presets_window"
            ),
            "Phone List": (
                lambda host: PhonesWindow(
                    host, self.connected_phones,
                    is_running=lambda: self.remote_server is not None,
                    on_kick=self.kick_phone,
                ),
                True, "phones_window"
            ),
            "Logs": (LogsWindow, True, "logs_window"),
            # Not stretched: it is laid out as a card around its banner.
            "About": (
                lambda host: AboutWindow(
                    host, self.server_details,
                    initial_result=self.latest_update,
                    on_result=self._apply_update_result,
                ),
                False, "about_window"
            ),
            "Backup": (
                lambda host: BackupWindow(
                    host, self.backup_store, self.user_store,
                    self.preset_store, self.settings, self.save_settings,
                    on_restored=self.on_backup_restored
                ),
                True, "backup_window"
            ),
            "Mixer Backup": (
                lambda host: ShowBackupWindow(
                    host, self.settings, self.save_settings,
                    lambda: self.worker, self.command_queue
                ),
                True, "show_backup_window"
            ),
            "Copy To": (
                lambda host: CopyToWindow(
                    host, lambda: self.worker, self.command_queue
                ),
                True, "copy_to_window"
            ),
            "Analyzer": (
                lambda host: AnalyzerWindow(
                    host, lambda: self.worker, self.command_queue
                ),
                True, "analyzer_window"
            ),
        }

    def _open_built_page(self, title):
        """Open one of the _built_pages, reusing it if it was kept.

        A page whose owner has on_show() is kept (hidden) when left
        rather than destroyed, and shown again next time. Building is
        cheap; it is Tk's first layout of a fresh page - its Treeview
        above all - that took 50-150ms and held the slide back before it
        started. on_show() brings a kept page up to date; on_hide(), if
        it has one, stops its timers while it is out of sight. Pages
        without on_show() are built afresh every time, as before.
        """
        build, fill, attribute = self._built_pages()[title]
        cached = self._page_cache.pop(title, None)

        if cached is not None and cached.window.winfo_exists():
            def build(_host, owner=cached):
                owner.on_show()
                return owner

        page = self._open_page(title, build=build, fill=fill)

        if page is not None:
            setattr(self, attribute, page)
        elif cached is not None and cached.window.winfo_exists():
            # The open did not happen (a slide under way, or the current
            # page refused to close) - keep the page for next time.
            self._page_cache[title] = cached

    def _largest_page_size(self):
        """The width and height the biggest page asks for.

        Every page is measured, the built-on-demand ones included: each is
        built into the hidden page host, measured and closed again. Done
        once, at startup, so the window can open at a size where no page
        ever needs it to grow.
        """
        sizes = []

        # Settings by section: only one is packed at a time, so the page
        # as a whole would report just whichever that is.
        for frame in (*self.settings_sections.values(), self.accounts_page):
            self.root.update_idletasks()
            sizes.append((frame.winfo_reqwidth(), frame.winfo_reqheight()))

        for build, fill, _attribute in self._built_pages().values():
            owner = build(self.page_host)
            self.root.update_idletasks()

            margin = 0 if fill else 2 * self.CARD_PAGE_MARGIN
            sizes.append((owner.window.winfo_reqwidth(),
                          owner.window.winfo_reqheight() + margin))

            getattr(owner, "close", owner.window.destroy)()

        return (max(width for width, _ in sizes),
                max(height for _, height in sizes))

    def _open_page(self, title, frame=None, build=None, fill=True,
                   sections=(), section_status=None):
        """Show a page over the mixer, sliding it in from the left.

        Either frame - a persistent page - or build, which makes the
        owner of a fresh one inside page_host and returns it. A page
        already open is closed first (and may refuse, see close_page),
        in which case nothing changes. Returns the owner built, if any.
        fill=False centres the page at its natural size instead of
        stretching it over the whole area - for About, which is laid out
        as a card around its banner. sections, if any, are listed in the
        sidebar under the title - see _show_page_sections, which also
        takes section_status.
        """
        if self._slide_job is not None:
            return None

        sidebar_moves = self._page is None

        if self._page is not None:
            if self._page[0] == title:
                return None

            if not self._take_down_page(confirm=True):
                return None

        owner = None

        if build is not None:
            owner = build(self.page_host)
            frame = owner.window

        if fill:
            frame.pack(fill="both", expand=True)
        else:
            frame.pack(anchor="n", pady=self.CARD_PAGE_MARGIN)

        self._page = (title, frame, owner)
        self.page_title_label.config(text=title)
        self._show_page_sections(sections, section_status)

        self.page_host.lift()
        self._slide(opening=True, sidebar=sidebar_moves)
        return owner

    def close_page(self):
        """Back: slide the page away and the sidebar menu back in.

        A page with work still running gets the chance to refuse first -
        its confirm_close() asks the operator - and stays exactly as it
        was if they say no.
        """
        if self._page is None or self._slide_job is not None:
            return

        owner = self._page[2]
        confirm = getattr(owner, "confirm_close", None)

        if confirm is not None and not confirm():
            return

        self._slide(
            opening=False, sidebar=True,
            on_done=lambda: self._take_down_page(confirm=False)
        )

    def _take_down_page(self, confirm):
        """Remove the current page from page_host. False if it refused."""
        title, frame, owner = self._page

        if owner is None:
            frame.pack_forget()
        else:
            if confirm and not getattr(owner, "confirm_close", lambda: True)():
                return False

            if hasattr(owner, "on_show"):
                # Kept for next time - see _open_built_page.
                getattr(owner, "on_hide", lambda: None)()
                frame.pack_forget()
                self._page_cache[title] = owner
            else:
                # close() where the page has one - it cancels its own
                # after() jobs, which would otherwise fire against a
                # destroyed widget.
                getattr(owner, "close", frame.destroy)()

        self._page = None
        return True

    def _slide(self, opening, sidebar, on_done=None):
        """Animate the page in or out, and the sidebar's panels with it.

        Eased out, so the movement starts quick and settles rather than
        stopping dead. Drawn with place() offsets on every step: the
        page's own layout is never redone mid-slide, only moved.
        """
        self.tab_gap.place_forget()
        self.aux_panel.meters_paused = True
        frame_seconds = self.SLIDE_MS / self.SLIDE_STEPS / 1000

        def place_at(shown):
            # shown: 1 means the page fully on screen.
            width = self.page_host.master.winfo_width()
            self.page_host.place(
                x=-round(width * (1 - shown)), y=0, relwidth=1, relheight=1
            )

            if sidebar:
                self._place_sidebar_panels(shown)

        # Lay everything out at the starting position before the clock
        # starts. A freshly built page's first layout takes several
        # frames' worth of time, and counted against the slide it made
        # the page jump a third of the way in on its first frame.
        place_at(0.0 if opening else 1.0)
        self.root.update_idletasks()
        started = time.monotonic()

        def step():
            frame_started = time.monotonic()
            t = min(1.0, (frame_started - started) * 1000 / self.SLIDE_MS)
            eased = 1 - (1 - t) ** 3
            place_at(eased if opening else 1 - eased)
            # Draw this frame now, so the time it took is known and the
            # next one can be scheduled on a steady beat rather than a
            # fixed gap after however long this one ran.
            self.root.update_idletasks()

            if t < 1.0:
                spent = time.monotonic() - frame_started
                delay = max(1, round((frame_seconds - spent) * 1000))
                self._slide_job = self.root.after(delay, step)
                return

            self._slide_job = None

            if not opening:
                self.page_host.place_forget()
            else:
                self._place_tab_gap()

            if on_done is not None:
                on_done()

            # Back on the mixer: let its meters run again.
            self.aux_panel.meters_paused = self._page is not None

        step()

    def _place_sidebar_panels(self, shown):
        """Menu sliding out to the left as the Back panel follows it in
        from the right - shown is 0 for the menu alone, 1 for Back."""
        offset = round(self.SIDEBAR_WIDTH * shown)
        self.sidebar_menu.place(x=-offset, y=0, relwidth=1, relheight=1)
        self.sidebar_back.place(
            x=self.SIDEBAR_WIDTH - offset, y=0, relwidth=1, relheight=1
        )

    def build_config_tab(self, parent):
        self.startup_section = StartupSection(
            parent, self.startup_options, self.set_startup_option
        )

        ttk.Separator(parent).pack(fill="x", padx=15)
        self.chat_name_section = ChatNameSection(
            parent,
            get_config=lambda: self.settings["tech_name"],
            set_config=self._set_tech_name_config,
            get_snapshots=self._known_snapshot_names,
        )

        ttk.Separator(parent).pack(fill="x", padx=15)
        self.sos_section = SosSection(
            parent,
            get_config=lambda: self.settings["sos"],
            set_config=self._set_sos_config,
            get_snapshots=self._known_snapshot_names,
        )

    def _set_tech_name_config(self, config):
        # Swapped whole: the phone server reads it from its own thread.
        self.settings["tech_name"] = config
        self.save_settings()
        self._refresh_chat_name()

    def _refresh_chat_name(self):
        """The Chat window's "Phones see your messages as" line, after
        the name may have changed - an edit, or a snapshot recall."""
        window = self.chat_window
        if window is not None and window.window.winfo_exists():
            window.update_name()

    def _set_sos_config(self, config):
        # Swapped whole: the phone server reads it from its own thread.
        self.settings["sos"] = config
        self.save_settings()

    def _set_voice_config(self, config):
        # Swapped whole: the voice threads read it from their own.
        self.settings["voice"] = config
        self.save_settings()
        self._apply_voice()

    def _apply_voice(self):
        """Voice to Text on the settings, with the live snapshot's model -
        which, if it is the one already loaded, changes nothing."""
        config = self.settings["voice"]
        if self._voice_test_device is not None:
            config = voice_to_text.mic_test_config(config,
                                                   self._voice_test_device)
        self.voice_engine.apply(config, self._voice_snapshot)

    def set_voice_test(self, device):
        """Starts a mic test on `device` (from voice_to_text's
        input_devices), or stops one with None and goes back to the
        interface setup in Settings."""
        self._voice_test_device = device
        self.voice_engine.last_text = ""
        self._apply_voice()

    def voice_snapshot(self):
        return self._voice_snapshot

    def _voice_config(self):
        """The voice config running now - a mic test's, while one is."""
        config = self.settings.get("voice") or voice_to_text.default_config()
        config = voice_to_text.for_snapshot(config, self._voice_snapshot)
        test = self._voice_test_device
        if test is not None:
            config = voice_to_text.mic_test_config(config, test)
        return config

    def voice_speaker(self, number):
        """(name, username or None) that channel `number`'s speech goes
        out under: its account, else its label, else "Ch N"."""
        item = voice_to_text.channel(self._voice_config(), number)
        user = item["user"]
        if user is not None and self.user_store.get(user) is None:
            user = None
        name = (self.user_store.display_name(user) if user else None) \
            or item["label"] or f"Ch {number}"
        return name, user

    def voice_highlight_words(self):
        """The highlight words for the snapshot live on the console."""
        worker = self.worker
        snapshot = worker.snapshot_name if worker is not None else None
        return voice_highlights.options_for(
            self._voice_config()["highlights"], snapshot)

    def voice_mark(self, text, language=None):
        """(text, highlights) for a line of Voice to Text: the live
        snapshot's highlight words, and scripture references if Settings
        has them on."""
        return voice_highlights.highlight(
            text, self.voice_highlight_words(),
            scripture=self._voice_config()["scripture"], language=language)

    def open_voice_live(self):
        window = self.voice_live_window
        if window is not None and window.window.winfo_exists():
            window.show()
            return

        def closed():
            self.voice_live_window = None

        self.voice_live_window = VoiceLiveWindow(
            self.root, self.voice_engine, get_speaker=self.voice_speaker,
            mark=self.voice_mark, on_closed=closed,
        )

    def _set_voice_to_chat(self, on):
        self.settings["voice_to_chat"] = bool(on)
        self.save_settings()
        log("info", "Voice to Text " + ("now posts" if on else "no longer posts")
            + " what it hears to the chat")

    def _set_live_web_config(self, config):
        self.settings["live_web"] = config
        self.save_settings()
        self._apply_live_web()

    def _apply_live_web(self):
        """Start, restart or stop the Live Text web page to match
        Settings - see services/live_text_web.py."""
        if self.live_web_server is not None:
            self.live_web_server.stop()
            self.live_web_server = None
        self.live_web_error = None

        config = self.settings["live_web"]
        if config["enabled"]:
            server = live_text_web.LiveTextWebServer(
                self.live_feed, config["port"],
                bind_ip=self.settings.get("remote_bind_ip") or ""
            )
            try:
                server.start()
                self.live_web_server = server
            except OSError as ex:
                self.live_web_error = ex.strerror or str(ex)
                log("error", f"Live Text web page could not start on port "
                    f"{config['port']}: {ex}")

        if self.live_web_panel is not None:
            self.live_web_panel.refresh()

    def _live_web_state(self):
        """(running, error, urls) for Settings' Live Text on the Web."""
        server = self.live_web_server
        if server is None:
            return False, self.live_web_error, []
        if server.bind_ip:
            addresses = [server.bind_ip]
        else:
            addresses = [ip for _label, ip in list_ipv4_interfaces()]
            # 169.254 is what Windows gives an adapter that found no
            # DHCP - a browser on the network is not going to be there,
            # so those are listed only if there is nothing else.
            routable = [ip for ip in addresses if not ip.startswith("169.254.")]
            addresses = routable or addresses
        return True, None, [f"http://{ip}:{server.port}/" for ip in addresses]

    def _on_voice_text(self, number, text, language=None):
        """One utterance Voice to Text heard on input channel `number`.
        Called from that channel's thread: the chat log takes its own
        lock and the phone server hands it to its own loop, and the Chat
        window catches up from process_messages."""
        name, user = self.voice_speaker(number)
        log("info", f"Voice to Text, channel {number} ({name}): {text}")

        # Live Text (window and web page) reads the engine's own history,
        # so it shows the line either way - this is only the chat.
        if not self.settings.get("voice_to_chat"):
            return

        # Matched against the live snapshot's words as it is heard, and
        # stamped on the message, as the Leader badge is.
        text, highlights = self.voice_mark(text, language)

        message = self.chat_log.add(
            KIND_VOICE, text, user=user, name=name,
            extra={"channel": number, "highlights": highlights},
        )

        server = self.remote_server
        if server is not None:
            server.send_tech_chat(message)

    def _follow_user_rename(self, old, new):
        """Keeps a channel tied to its account through a rename made on a
        phone. On the Tkinter thread - see process_messages."""
        config = self.settings.get("voice")
        if not config:
            return
        setups = [config["channels"], *config["snapshot_channels"].values()]
        if not any(item["user"] == old
                   for channels in setups for item in channels.values()):
            return
        config = json.loads(json.dumps(config))
        for channels in [config["channels"],
                         *config["snapshot_channels"].values()]:
            for item in channels.values():
                if item["user"] == old:
                    item["user"] = new
        self._set_voice_config(voice_to_text.normalize(config))
        self.voice_section.refresh()

    def _known_snapshot_names(self):
        worker = self.worker
        return sorted(set(worker.snapshot_names.values())) if worker else []

    def build_digico_section(self, parent):
        """Settings > Connections > DiGiCo: where the console is, the
        ports to talk to it and the phones on, and which network card
        each of those goes through."""
        # On/off for the console connection - the same as the sidebar's
        # Connect / Disconnect button, and kept in step with it by
        # _update_connect_button.
        heading = ttk.Frame(parent, padding=(15, 15, 15, 0))
        heading.pack(fill="x")

        ttk.Label(
            heading, text="DiGiCo Network", font=("TkDefaultFont", 10, "bold")
        ).pack(side="left")

        self.digico_switch_var = tk.BooleanVar(value=self._session_active())
        ttk.Checkbutton(
            heading, style="Switch.TCheckbutton",
            variable=self.digico_switch_var,
            command=self._on_digico_switch,
        ).pack(side="left", padx=(12, 0))

        frame = ttk.Frame(parent, padding=15)
        frame.pack(fill="x")

        port_vcmd = (parent.register(self._validate_port_input), "%P")
        bold = ("TkDefaultFont", 10, "bold")

        def port_entry(row, value):
            entry = ttk.Entry(frame, width=15, validate="key",
                              validatecommand=port_vcmd)
            entry.insert(0, value)
            entry.grid(row=row, column=1, padx=5, pady=5, sticky="w")
            return entry

        # --- Connection 1 ---

        ttk.Label(frame, text="Connection 1", font=bold).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )

        ttk.Label(frame, text="Mixer IP Address").grid(
            row=1, column=0, sticky="w"
        )

        self.ip_entry = ttk.Entry(frame, width=25)
        self.ip_entry.insert(0, self.settings["mixer_ip"])
        self.ip_entry.grid(row=1, column=1, padx=5, pady=5, sticky="w")

        # Which network card to reach the console from. The entry beside
        # it is the console's own address; this is our end of that
        # conversation.
        self.mixer_nic_combo = ttk.Combobox(frame, width=26, state="readonly")
        self.mixer_nic_combo.grid(row=1, column=2, padx=5, pady=5, sticky="w")

        ttk.Label(frame, text="Send Port").grid(row=2, column=0, sticky="w")
        self.send_port_entry = port_entry(2, self.settings["send_port"])

        ttk.Label(frame, text="Rec Port").grid(row=3, column=0, sticky="w")
        self.recv_port_entry = port_entry(3, self.settings["recv_port"])

        # --- Connection 2: a second External Control device on the
        # console, with its own pair of ports there ---

        second_heading = ttk.Frame(frame)
        second_heading.grid(row=4, column=0, columnspan=3, sticky="w",
                            pady=(14, 0))
        ttk.Label(second_heading, text="Connection 2", font=bold).pack(
            side="left"
        )
        self.mixer2_var = tk.BooleanVar(
            value=bool(self.settings.get("mixer2_enabled"))
        )
        ttk.Checkbutton(
            second_heading, style="Switch.TCheckbutton",
            variable=self.mixer2_var, command=self._on_mixer2_toggled,
        ).pack(side="left", padx=(12, 0))

        ttk.Label(frame, text="Mixer IP Address").grid(
            row=5, column=0, sticky="w"
        )
        self.ip2_entry = ttk.Entry(frame, width=25)
        self.ip2_entry.insert(0, self.settings.get("mixer2_ip", ""))
        self.ip2_entry.grid(row=5, column=1, padx=5, pady=5, sticky="w")

        self.mixer2_nic_combo = ttk.Combobox(frame, width=26, state="readonly")
        self.mixer2_nic_combo.grid(row=5, column=2, padx=5, pady=5,
                                   sticky="w")

        ttk.Label(frame, text="Send Port").grid(row=6, column=0, sticky="w")
        self.send_port2_entry = port_entry(6, self.settings.get("send_port2", ""))

        ttk.Label(frame, text="Rec Port").grid(row=7, column=0, sticky="w")
        self.recv_port2_entry = port_entry(7, self.settings.get("recv_port2", ""))

        ttk.Label(frame, text="Communication").grid(
            row=8, column=0, sticky="w"
        )
        self.link_mode_combo = ttk.Combobox(
            frame, width=22, state="readonly",
            values=list(LINK_MODES.values())
        )
        self.link_mode_combo.set(
            LINK_MODES.get(self.settings.get("link_mode"),
                           LINK_MODES[LINK_FAILOVER])
        )
        self.link_mode_combo.grid(row=8, column=1, padx=5, pady=5, sticky="w")
        self.link_mode_combo.bind("<<ComboboxSelected>>",
                                  lambda event: self._on_link_mode_chosen())

        self.link_mode_hint = ttk.Label(
            frame, foreground="#888888", wraplength=420, justify="left"
        )
        self.link_mode_hint.grid(row=8, column=2, padx=5, sticky="w")

        # Which connection is carrying traffic, while connected.
        self.link_status_label = ttk.Label(frame, text="", wraplength=780,
                                           justify="left")
        self.link_status_label.grid(row=9, column=0, columnspan=3,
                                    sticky="w", pady=(4, 0))
        self._link_status_shown = ""

        # --- The phones ---

        ttk.Label(frame, text="Phones", font=bold).grid(
            row=10, column=0, columnspan=3, sticky="w", pady=(14, 0)
        )

        ttk.Label(frame, text="Remote Port").grid(
            row=11, column=0, sticky="w"
        )
        self.remote_port_entry = port_entry(11, self.settings["remote_port"])

        # Which network card the phones connect to. Pinning it also pins
        # what the server advertises over mDNS, so a phone that discovers
        # it is handed an address that is actually being listened on.
        self.remote_nic_combo = ttk.Combobox(frame, width=26, state="readonly")
        self.remote_nic_combo.grid(row=11, column=2, padx=5, pady=5, sticky="w")

        ttk.Label(
            frame,
            text="Adapter chooses which network card a connection uses. "
                 "Leave on Automatic unless this machine has more than one. "
                 "Changes take effect the next time CLMix connects.",
            wraplength=780,
            justify="left"
        ).grid(row=12, column=0, columnspan=3, sticky="w", pady=(12, 0))

        self._refresh_nic_choices()
        self._update_mixer2_widgets()

        # App Capture below the connection it stands in for - it uses
        # these same ports and the Remote adapter's network.
        ttk.Separator(parent).pack(fill="x", padx=15)
        self.build_capture_section(parent)

    def build_capture_section(self, parent):
        """DiGiCo App Capture, in Settings > Connections > DiGiCo below
        the console's own connection settings."""
        frame = ttk.Frame(parent, padding=15)
        frame.pack(fill="both", expand=True)

        heading = ttk.Frame(frame)
        heading.pack(fill="x")

        ttk.Label(
            heading, text="DiGiCo App Capture", font=("TkDefaultFont", 10, "bold")
        ).pack(side="left")

        self.capture_var = tk.BooleanVar(
            value=bool(self.settings.get("digico_capture"))
        )
        ttk.Checkbutton(
            heading,
            style="Switch.TCheckbutton",
            variable=self.capture_var,
            command=self._on_capture_toggled
        ).pack(side="left", padx=(12, 0))

        ttk.Button(
            heading, text="Open Capture Folder",
            command=self._open_capture_folder
        ).pack(side="right")

        ttk.Label(
            frame,
            text="Stands in for the console so the official DiGiCo app can "
                 "connect to this computer instead. Everything is passed "
                 "through unchanged in both directions and recorded to a "
                 "capture file. Set the app to the same ports as above; it "
                 "finds this computer on the Server adapter's network. "
                 "While on, CLMix works only as this bridge: its own "
                 "controls, meters and phone connections are locked.",
            wraplength=780,
            justify="left"
        ).pack(fill="x", pady=(8, 0))

        control_row = ttk.Frame(frame)
        control_row.pack(fill="x", pady=(10, 0))

        self.capture_control_var = tk.BooleanVar(
            value=bool(self.settings.get("digico_capture_control"))
        )
        ttk.Checkbutton(
            control_row,
            text="Keep CLMix usable while capturing",
            variable=self.capture_control_var,
            command=self._on_capture_control_toggled
        ).pack(side="left")

        ttk.Label(
            frame,
            text="With that on, the mixer view, the meters and the phones "
                 "all go on working through a capture. The console keeps "
                 "one meter list for everyone, so CLMix takes it over and "
                 "answers the app's meters from it - both sides see their "
                 "own, and neither knows. Everything CLMix sends is still "
                 "recorded, marked CLMIX->MIXER, so the capture stays "
                 "readable; it just has two clients in it rather than only "
                 "the app.",
            wraplength=780,
            justify="left",
            foreground="#888888"
        ).pack(fill="x", pady=(4, 0))

        self.capture_status_label = ttk.Label(
            frame, text="", wraplength=780, justify="left"
        )
        self.capture_status_label.pack(fill="x", pady=(8, 0))
        self._refresh_capture_status()

        self._build_capture_view(frame)

    # Direction colors in the live view. Mid-tone on purpose, so the same
    # value reads on both the light and the dark theme's background.
    CAPTURE_VIEW_COLORS = {
        "APP->MIXER": "#4a9eda",
        "MIXER->APP": "#5bb85b",
        "CLMIX->MIXER": "#8a8a8a",
        "MIXER->CLMIX": "#8a8a8a",
        "hex": "#8a8a8a",
        "note": "#d9a441",
    }

    # Lines the live view keeps before trimming its oldest. Plenty to
    # scroll back through a connect sequence; the file keeps the rest.
    CAPTURE_VIEW_MAX_LINES = 2000

    def _build_capture_view(self, parent):
        """Live view of the capture, as it is being written.

        A reading aid, not the record: the same fields as the file, but
        with the time cut to the second's fraction and the hex dimmed, so
        the addresses stand out. The file is what to study afterwards.
        """
        view = ttk.Frame(parent)
        view.pack(fill="both", expand=True, pady=(10, 0))
        view.rowconfigure(0, weight=1)
        view.columnconfigure(0, weight=1)

        # The fixed font's real family, not ("TkFixedFont", 9): in a tuple
        # Tk reads that name as a family, finds none called it, and falls
        # back to the proportional UI font - which undoes the column
        # layout in _capture_view_chunks.
        mono = tkfont.nametofont("TkFixedFont").actual("family")

        self.capture_view = tk.Text(
            view, wrap="none", state="disabled", height=10, font=(mono, 9)
        )
        y_scroll = ttk.Scrollbar(view, orient="vertical",
                                 command=self.capture_view.yview)
        x_scroll = ttk.Scrollbar(view, orient="horizontal",
                                 command=self.capture_view.xview)
        self.capture_view.configure(
            yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set
        )

        self.capture_view.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")

        for tag, color in self.CAPTURE_VIEW_COLORS.items():
            self.capture_view.tag_configure(tag, foreground=color)

        # The bridge whose records are on screen, and the last one shown.
        # Kept after that bridge stops, so its final lines stay readable
        # until the next capture starts.
        self._capture_view_bridge = None
        self._capture_view_seq = 0

        self._reset_capture_view(
            "Traffic appears here live while DiGiCo App mode is running."
        )

    def _reset_capture_view(self, placeholder=None):
        self.capture_view.configure(state="normal")
        self.capture_view.delete("1.0", "end")

        if placeholder:
            self.capture_view.insert("end", placeholder + "\n", "hex")

        self.capture_view.configure(state="disabled")

    @staticmethod
    def _capture_view_chunks(record):
        """(text, tag) pieces for one record, laid out in fixed columns."""
        if record[0] == "note":
            _kind, stamp, text = record
            return [(f"{stamp[11:23]}  # {text}\n", "note")]

        _kind, stamp, direction, peer, length, decoded, raw = record
        return [
            (f"{stamp[11:23]}  ", ""),
            (f"{direction:<13}", direction),
            (f"{peer:<22}{length:>5}  {decoded}  ", ""),
            (f"{raw}\n", "hex"),
        ]

    def _refresh_capture_view(self):
        bridge = self.capture_bridge

        if bridge is not None and bridge is not self._capture_view_bridge:
            # A new capture: start the view over, the way the file does.
            self._capture_view_bridge = bridge
            self._capture_view_seq = 0
            self._reset_capture_view()

        bridge = self._capture_view_bridge

        if bridge is None:
            return

        records = bridge.recent_records(self._capture_view_seq)

        if not records:
            return

        self._capture_view_seq = records[-1][0]

        args = []
        for _seq, record in records:
            for text, tag in self._capture_view_chunks(record):
                args.extend((text, tag))

        view = self.capture_view
        # Only follow new lines if already at the bottom - scrolling up to
        # read something must not be yanked away by the next packet.
        at_bottom = view.yview()[1] >= 0.999

        view.configure(state="normal")
        # One insert for the whole batch rather than one per line; a
        # connect sequence lands as a hundred-odd records at once.
        view.insert("end", *args)

        excess = int(view.index("end-1c").split(".")[0]) - \
            self.CAPTURE_VIEW_MAX_LINES
        if excess > 0:
            view.delete("1.0", f"{excess + 1}.0")

        view.configure(state="disabled")

        if at_bottom:
            view.see("end")

    def _refresh_nic_choices(self):
        """Fill both adapter dropdowns from the adapters present right now.

        Keeps whatever is already selected if that adapter still exists,
        so reopening Setup (or switching tabs, which refreshes) does not
        throw away a choice that has not been connected with yet.
        Otherwise it falls back to what was saved.

        An adapter that was saved but is now gone - a cable pulled, or
        settings carried to another machine - is kept in the list marked
        unavailable rather than silently swapped for Automatic, which
        would look like the setting had been forgotten.
        """
        interfaces = list_ipv4_interfaces()
        self._nic_ip_by_label = {label: ip for label, ip in interfaces}

        for combo, setting in (
            (self.mixer_nic_combo, "mixer_bind_ip"),
            (self.mixer2_nic_combo, "mixer2_bind_ip"),
            (self.remote_nic_combo, "remote_bind_ip"),
        ):
            current = combo.get()
            wanted = current if current in self._nic_ip_by_label else \
                self._nic_label_for(self.settings.get(setting, ""), interfaces)

            values = [self.NIC_AUTOMATIC] + [label for label, _ in interfaces]

            if wanted not in values:
                values.append(wanted)

            combo.configure(values=values)
            combo.set(wanted)

    def _nic_label_for(self, ip, interfaces):
        if not ip:
            return self.NIC_AUTOMATIC

        for label, address in interfaces:
            if address == ip:
                return label

        return f"{ip} (unavailable)"

    def _selected_nic_ip(self, combo):
        """The address a dropdown is pointing at - "" for Automatic."""
        label = combo.get()

        if not label or label == self.NIC_AUTOMATIC:
            return ""

        if label in self._nic_ip_by_label:
            return self._nic_ip_by_label[label]

        # "<ip> (unavailable)" - hand back the address so connect() can
        # say so plainly rather than binding to nothing.
        return label.split(" ", 1)[0]

    def open_settings_window(self):
        sections = []

        for heading, names in self.settings_groups:
            if heading is not None:
                sections.append((heading, None))
            sections.extend((name, self._show_settings_section)
                            for name in names)

        self._open_page("Settings", frame=self.settings_page,
                        sections=sections,
                        section_status=self._settings_section_status)

    def _settings_section_status(self, name):
        """The badge beside a Connections or Add-ins section - see
        _show_page_sections."""
        if name == "DiGiCo":
            return self._digico_link_state()
        if name == "BitFocus":
            return self._companion_link_state()
        return None

    def _digico_link_state(self):
        """"ok" while connected to the console, "fail" while a dropped or
        failed connection is being retried. None otherwise: disconnected
        on purpose, or still connecting."""
        if self._status_phase == "ready":
            # With two connections, one not answering is a failure to
            # see to even while the other keeps the session up.
            worker = self.worker
            if worker is not None and any(
                    state != "active" and state != "standby"
                    for _name, state in worker.link_status()):
                return "fail"
            return "ok"
        if self._status_phase == "reconnecting":
            return "fail"
        if self._status_phase == "idle" and self._failure_reason \
                and not self._user_disconnected:
            return "fail"
        return None

    def _companion_link_state(self):
        """"ok" while Companion is heard from or listening, "fail" if the
        bridge could not start or Companion is not there - see
        CompanionBridge.link_state, which the BitFocus page's status line
        shows too. None while it is off or there is nothing to go on."""
        if not (self.settings.get("companion") or {}).get("enabled"):
            return None
        if self._companion_error:
            return "fail"

        bridge = self.companion_bridge
        if bridge is None:
            return None

        return bridge.link_state()[0]

    def _show_settings_section(self, name):
        if name == "General":
            # Launch on Startup lives in the desktop's login list, which
            # can change from outside CLMix.
            self.startup_section.refresh()
        elif name == "AUX Setup":
            # Rebuilt outright rather than refreshed: its rows are laid
            # out from the aux list and colored with values read at build
            # time, so there is nothing to update in place.
            self.aux_visibility_panel.rebuild()
        elif name == "Voice to Text":
            # Accounts and audio devices come and go while it is hidden.
            self.voice_section.refresh_devices()
            self.voice_section.refresh()

        for section_name, frame in self.settings_sections.items():
            if section_name == name:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        self._mark_section(name)

    def open_accounts_window(self):
        self.access_panel.refresh_list()
        self._open_page("Accounts", frame=self.accounts_page)

    def _validate_port_input(self, proposed):
        # Caps keystroke entry at 5 digits (max valid port is 65535) -
        # full range/validity is still checked at connect() time via
        # _is_valid_port, since a 5-digit string can still be > 65535.
        return proposed == "" or (proposed.isdigit() and len(proposed) <= 5)

    @staticmethod
    def _is_valid_ip(value):
        try:
            ipaddress.IPv4Address(value)
            return True
        except ValueError:
            return False

    @staticmethod
    def _is_valid_port(value):
        return value.isdigit() and 1 <= int(value) <= 65535

    @staticmethod
    def load_settings():
        defaults = {
            "mixer_ip": "192.168.1.100",
            "send_port": "10023",
            "recv_port": "10024",
            "remote_port": "8765",
            # Empty means "any adapter" - see MainWindow._refresh_nic_choices.
            "mixer_bind_ip": "",
            "remote_bind_ip": "",
            # A second connection to the console - see MixerLink - and
            # how the two share the traffic (LINK_MODES).
            "mixer2_enabled": False,
            "mixer2_ip": "",
            "send_port2": "",
            "recv_port2": "",
            "mixer2_bind_ip": "",
            "link_mode": LINK_FAILOVER,
            "hidden_auxes": [],
            "backup_dir": None,
            "digico_capture": False,
            # Whether a capture leaves CLMix usable - see
            # _set_digico_mode. Off by default: a capture taken to learn
            # what the official app does is worth more with only the app
            # in it.
            "digico_capture_control": False,
            # None means services.show_backup.DEFAULT_ROOT.
            "show_backup_dir": None,
            # Connect to the mixer by itself once the window is up - see
            # _connect_on_launch. Its sibling switch, Launch on Startup,
            # has no entry here on purpose: that one lives in the
            # desktop's own login list, which services/autostart.py reads
            # back directly rather than mirroring here.
            "connect_on_launch": False,
            # Bitfocus Companion bridge - see services/companion_bridge.py
            # for the keys, which normalize_settings fills in.
            "companion": normalize_settings(None),
            # The SOS button's choices - see services/sos_options.py.
            "sos": sos_options.default_config(),
            # The name the desktop chats under, per snapshot - see
            # services/chat_log.py's normalize_tech_names.
            "tech_name": normalize_tech_names(None),
            # Voice to Text - see services/voice_to_text.py's normalize.
            "voice": voice_to_text.default_config(),
            # Live Text in a web browser - see services/live_text_web.py.
            "live_web": live_text_web.default_config(),
            # Whether what Voice to Text hears is also posted to the chat
            # (and so to the phones). Off: Live Text only.
            "voice_to_chat": False,
        }

        try:
            with open(SETTINGS_PATH) as f:
                defaults.update(json.load(f))
        except (OSError, json.JSONDecodeError):
            pass

        defaults["sos"] = sos_options.normalize(defaults.get("sos"))
        defaults["tech_name"] = normalize_tech_names(defaults.get("tech_name"))
        defaults["voice"] = voice_to_text.normalize(defaults.get("voice"))
        defaults["live_web"] = live_text_web.normalize(defaults.get("live_web"))
        return defaults

    def save_settings(self):
        try:
            with open(SETTINGS_PATH, "w") as f:
                json.dump(self.settings, f)
        except OSError as ex:
            log("error", f"Failed to save settings: {ex!r}")

    def get_hidden_auxes(self):
        return set(self.settings.get("hidden_auxes", []))

    def apply_theme(self):
        # CLMix is dark at all times - there is no light theme to pick.
        sv_ttk.set_theme("dark")
        self._hook_palette_recolor()
        self._recolor_widgets()

    def _hook_palette_recolor(self):
        """Re-apply our own colours *after* sv_ttk's palette pass.

        sv_ttk answers <<ThemeChanged>> with tk_setPalette, and that event
        is delivered later from the event loop - so the _recolor_widgets()
        call in apply_theme() always runs *before* it. On Tk 8.6 that
        ordering never mattered: its palette only repaints widgets still
        on their default colours. Tk 9 (what python.org's Python 3.14
        ships) repaints every plain tk widget unconditionally, so every
        colour we had just set - the section-dark labels and canvas, the
        channel strips - was overwritten with the theme's generic
        background a moment later. Appending to the same binding sv_ttk
        uses runs our pass straight after its own, every time it fires.

        Bound once, and only after the first set_theme(): sv_ttk sources
        the Tcl side that installs its binding on that call, and a "+"
        binding registered before it would run ahead of it instead.
        Bound on the root's window class because that is what sv_ttk
        binds on - and this app renames the class (see WM_CLASS_NAME), so
        the name has to be read back rather than assumed to be "Tk".
        """
        if self._palette_recolor_hooked:
            return

        self.root.bind_class(
            self.root.winfo_class(), "<<ThemeChanged>>",
            lambda event: self._recolor_widgets(), add="+"
        )
        self._palette_recolor_hooked = True

    def _recolor_widgets(self):
        bg = panel_bg(self.root)
        self.root.configure(bg=bg)
        self._configure_sidebar_styles()

        if getattr(self, "sections_canvas", None) is not None:
            self._draw_sections()

        if getattr(self, "indicator", None) is not None:
            self.indicator.configure(bg=bg)

        if getattr(self, "aux_panel", None) is not None:
            self.aux_panel.apply_theme()

        if getattr(self, "digico_overlay_labels", None) is not None:
            self._recolor_digico_overlay()

        if getattr(self, "aux_visibility_panel", None) is not None:
            self.aux_visibility_panel.rebuild()

        if getattr(self, "about_window", None) is not None and \
                self.about_window.window.winfo_exists():
            self.about_window.apply_theme()

    def _session_active(self):
        """Whether a connection is up, being made, or queued to retry.

        Deliberately not "is there a worker": between a dropped link and
        the retry firing there is no worker, yet the app is still working
        on the operator's behalf and the button has to offer a way out of
        that.
        """
        # The phase matters as well as the worker: connect() enters
        # "connecting" before the worker exists, and without this that
        # gap would show "Connect" - and a click landing in it would
        # start a second worker rather than cancelling the first.
        return (self.worker is not None
                or self._reconnect_job is not None
                or self._status_phase in self.BUSY_PHASES)

    LINK_MODE_HINTS = {
        LINK_FAILOVER: "Connection 1 carries everything; Connection 2 takes "
                       "over while 1 is not answering.",
        LINK_BALANCED: "Both carry traffic, shared out by control. If one "
                       "stops answering, the other carries it all.",
    }

    def _selected_link_mode(self):
        label = self.link_mode_combo.get()
        return next((mode for mode, name in LINK_MODES.items()
                     if name == label), LINK_FAILOVER)

    def _on_mixer2_toggled(self):
        on = bool(self.mixer2_var.get())

        self.settings["mixer2_enabled"] = on
        self.save_settings()
        # First: a disabled entry ignores the insert below.
        self._update_mixer2_widgets()

        # A second device on the same console is usually at the same
        # address - only its ports differ - so start it there.
        if on and not self.ip2_entry.get().strip():
            self.ip2_entry.insert(0, self.ip_entry.get().strip())

    def _on_link_mode_chosen(self):
        self.settings["link_mode"] = self._selected_link_mode()
        self.save_settings()
        self._update_mixer2_widgets()

    def _update_mixer2_widgets(self):
        """Connection 2's fields and the Communication choice only mean
        anything while Connection 2 is switched on."""
        on = bool(self.mixer2_var.get())

        for widget in (self.ip2_entry, self.send_port2_entry,
                       self.recv_port2_entry):
            widget.state(["!disabled"] if on else ["disabled"])

        for combo in (self.mixer2_nic_combo, self.link_mode_combo):
            combo.state(["!disabled", "readonly"] if on
                        else ["disabled"])

        self.link_mode_hint.configure(
            text=self.LINK_MODE_HINTS[self._selected_link_mode()] if on
            else "Switch Connection 2 on to share or back up Connection 1."
        )

    def _refresh_link_status(self):
        """The DiGiCo tab's line saying what each connection is doing,
        while there is more than one."""
        worker = self.worker
        text = ""

        if worker is not None and worker.is_alive() and len(worker.links) > 1:
            text = "   ".join(f"{name}: {state}"
                               for name, state in worker.link_status())

        if text != self._link_status_shown:
            self._link_status_shown = text
            self.link_status_label.configure(text=text)

    def _on_digico_switch(self):
        """The DiGiCo tab's switch: connect with the settings beneath it,
        or disconnect - as the sidebar's button does."""
        if self.digico_switch_var.get():
            if not self._session_active():
                self.connect()
        elif self._session_active():
            self.disconnect()

        # connect() can refuse (a bad address or port) without changing
        # phase, which would leave the switch on with nothing running.
        self._update_connect_button()

    def _update_connect_button(self):
        active = self._session_active()

        switch = getattr(self, "digico_switch_var", None)
        if switch is not None and switch.get() != active:
            switch.set(active)
        # Accent only while it offers to connect - the one action the
        # sidebar is there to invite. Disconnect shouldn't shout.
        self.connect_btn.config(
            text="Disconnect" if active else "Connect",
            style="TButton" if active else "Accent.TButton"
        )

        shown = self._status_phase == "ready" or self._resyncing
        if shown and not self.sync_btn.winfo_manager():
            self.sync_btn.pack(side="left", padx=(6, 0))
        elif not shown and self.sync_btn.winfo_manager():
            self.sync_btn.pack_forget()

        # Greyed while one runs, rather than queueing a second.
        self.sync_btn.state(["disabled" if self._resyncing else "!disabled"])

    def _status_text_and_color(self):
        """What the status line should read right now."""
        if self._status_phase == "connecting":
            return "Connecting", "orange"

        if self._status_phase == "loading":
            # Published by the worker as it walks the boot sequence, so
            # this names the parameter actually outstanding rather than
            # just saying "busy".
            stage = self.worker.loading_stage if self.worker else None
            verb = "Resyncing" if self._resyncing else "Loading"
            return f"{verb} {stage}" if stage else verb, "orange"

        if self._status_phase == "ready":
            return "Connected", "green"

        if self._status_phase == "reconnecting":
            reason = self._failure_reason or "Disconnected"
            remaining = 0

            if self._reconnect_at is not None:
                remaining = max(0, math.ceil(self._reconnect_at - time.monotonic()))

            return f"{reason} - trying again in {remaining}s", "orange"

        return "Disconnected", "red"

    def _render_status(self):
        text, color = self._status_text_and_color()
        self.status_label.config(text=text)

        busy = self._status_phase in self.BUSY_PHASES

        if busy:
            self.indicator.itemconfig(self.light, state="hidden")
            self.indicator.itemconfig(
                self.spinner, state="normal",
                outline=color, start=self._spinner_angle
            )
        else:
            self.indicator.itemconfig(self.spinner, state="hidden")
            self.indicator.itemconfig(self.light, state="normal", fill=color)

    def _tick_status(self):
        self._poll_section_status()
        if getattr(self, "link_status_label", None) is not None:
            self._refresh_link_status()

        if self._status_phase in self.BUSY_PHASES:
            self._spinner_angle = \
                (self._spinner_angle + self.SPINNER_STEP_DEGREES) % 360
            # Repainted every tick regardless of whether the phase moved:
            # the loading stage and the retry countdown both change
            # underneath a phase that stays put.
            self._render_status()

        self.root.after(self.STATUS_TICK_MS, self._tick_status)

    def _set_status_phase(self, phase):
        self._status_phase = phase
        self._update_connect_button()
        self._render_status()

    def on_sync_button(self):
        """Pull the console's channel and aux names, layout, banks and
        snapshot again, as Connect does, without disconnecting - so the
        phones stay on. For a desk changed since connecting (strips
        renamed, a different session loaded) that CLMix was not told
        about."""
        worker = self.worker

        if worker is None or not worker.is_alive() or not worker.loaded:
            return

        if worker.bridge_only:
            # Loading's queries go straight to the console, and would land
            # in the middle of the DiGiCo app's session.
            log("warning", "Resync is off while DiGiCo App Capture has "
                "CLMix locked")
            return

        log("info", "Resync pressed")
        worker.request_resync()

    def on_connect_button(self):
        if self._session_active():
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        log("debug", "Connect button pressed")

        if self.worker is not None:
            log("debug", "Worker already running, ignoring")
            return

        mixer_ip = self.ip_entry.get().strip()
        send_port = self.send_port_entry.get().strip()
        recv_port = self.recv_port_entry.get().strip()
        remote_port = self.remote_port_entry.get().strip()

        if not self._is_valid_ip(mixer_ip):
            log("error", f"Invalid mixer IP address: {mixer_ip!r}")
            self.status_label.config(text="Invalid mixer IP")
            return

        if not self._is_valid_port(send_port):
            log("error", f"Invalid send port: {send_port!r}")
            self.status_label.config(text="Invalid send port")
            return

        if not self._is_valid_port(recv_port):
            log("error", f"Invalid receive port: {recv_port!r}")
            self.status_label.config(text="Invalid receive port")
            return

        if not self._is_valid_port(remote_port):
            log("error", f"Invalid remote port: {remote_port!r}")
            self.status_label.config(text="Invalid remote port")
            return

        log("debug", f"mixer_ip={mixer_ip!r} send_port={send_port!r} "
            f"recv_port={recv_port!r} remote_port={remote_port!r}")

        mixer_bind_ip = self._selected_nic_ip(self.mixer_nic_combo)
        remote_bind_ip = self._selected_nic_ip(self.remote_nic_combo)

        mixer2_enabled = bool(self.mixer2_var.get())
        mixer2_ip = self.ip2_entry.get().strip()
        send_port2 = self.send_port2_entry.get().strip()
        recv_port2 = self.recv_port2_entry.get().strip()
        mixer2_bind_ip = self._selected_nic_ip(self.mixer2_nic_combo)
        link_mode = self._selected_link_mode()

        if mixer2_enabled:
            problem = None

            if not self._is_valid_ip(mixer2_ip):
                problem = "Invalid Connection 2 IP"
            elif not self._is_valid_port(send_port2):
                problem = "Invalid Connection 2 send port"
            elif not self._is_valid_port(recv_port2):
                problem = "Invalid Connection 2 receive port"
            elif int(recv_port2) == int(recv_port) and not (
                    mixer_bind_ip and mixer2_bind_ip
                    and mixer_bind_ip != mixer2_bind_ip):
                # Both would listen on the same port of the same adapter.
                problem = "Connection 2 needs its own Rec Port"

            if problem:
                log("error", problem)
                self.status_label.config(text=problem)
                return

        # Checked before anything is started: binding to an address the
        # machine no longer has fails deep inside the worker thread as a
        # bare OS error, which says nothing about which dropdown caused it.
        available = {ip for _, ip in list_ipv4_interfaces()}

        for address, name in ((mixer_bind_ip, "Mixer"),
                              (mixer2_bind_ip if mixer2_enabled else "",
                               "Connection 2"),
                              (remote_bind_ip, "Server")):
            if address and address not in available:
                log("error", f"{name} adapter {address} is not available")
                self.status_label.config(text=f"{name} adapter unavailable")
                return

        live_web_moved = remote_bind_ip != self.settings.get("remote_bind_ip")

        self.settings.update({
            "mixer_ip": mixer_ip,
            "send_port": send_port,
            "recv_port": recv_port,
            "remote_port": remote_port,
            "mixer_bind_ip": mixer_bind_ip,
            "remote_bind_ip": remote_bind_ip,
            "mixer2_enabled": mixer2_enabled,
            "mixer2_ip": mixer2_ip,
            "send_port2": send_port2,
            "recv_port2": recv_port2,
            "mixer2_bind_ip": mixer2_bind_ip,
            "link_mode": link_mode,
        })
        self.save_settings()

        if live_web_moved:
            # It listens on the phone server's adapter.
            self._apply_live_web()

        self._user_disconnected = False

        if self._reconnect_job is not None:
            self.root.after_cancel(self._reconnect_job)
            self._reconnect_job = None

        self._was_loaded = False
        self._reconnect_at = None
        # Cleared per attempt, so the reason shown always belongs to the
        # attempt that just failed rather than an older one.
        self._failure_reason = None
        self._set_status_phase("connecting")

        self.worker = MixerWorker(
            mixer_ip,
            int(send_port),
            int(recv_port),
            self.command_queue,
            self.message_queue,
            bind_ip=mixer_bind_ip,
            second_link=(
                mixer2_ip, int(send_port2), int(recv_port2), mixer2_bind_ip
            ) if mixer2_enabled else None,
            link_mode=link_mode,
        )

        if self.settings.get("digico_capture"):
            # Before the worker starts, so nothing the panel queues on
            # load - its first meter subscription included - ever reaches
            # the console.
            self.worker.apply_capture_mode(True, self._capture_allows_control())

        self.worker.companion = self.companion_bridge

        self.worker.start()
        log("debug", "Worker thread started")

        self.remote_server = RemoteServer(
            lambda: self.worker, self.command_queue, int(remote_port),
            self.user_store, self.preset_store,
            get_hidden_auxes=self.get_hidden_auxes,
            bind_ip=remote_bind_ip,
            # From the server's thread; shown from process_messages.
            on_sos=lambda sos: self.message_queue.put(("sos", sos)),
            # A sound tech cleared one from their phone - its window here
            # goes too. See show_sos.
            on_sos_cleared=lambda alert_id, by: self.message_queue.put(
                ("sos_cleared", (alert_id, by))
            ),
            chat_log=self.chat_log,
            # .get: reload_settings empties the dict for a moment.
            get_sos_config=lambda: self.settings.get("sos")
            or sos_options.default_config(),
            get_tech_name=self.tech_name,
            on_user_renamed=lambda old, new: self.message_queue.put(
                ("user_renamed", (old, new))
            ),
        )

        if self.settings.get("digico_capture") and \
                not self._capture_allows_control():
            self.remote_server.locked_reason = self.DIGICO_MODE_MESSAGE

        self.remote_server.start()

    def disconnect(self, user_initiated=True):

        self._user_disconnected = user_initiated

        if self._reconnect_job is not None:
            self.root.after_cancel(self._reconnect_job)
            self._reconnect_job = None

        self._reconnect_at = None

        if user_initiated:
            # An explicit disconnect clears the failure notice too - the
            # operator is no longer waiting on anything, so the status
            # line should not keep explaining why the last attempt died.
            self._failure_reason = None

        self._set_status_phase("idle")

        self._stop_capture()

        if self.worker:
            # Stopping the running flag is enough - the worker's own loop
            # notices within one recv-socket timeout (<=0.1s). Nothing
            # sends "STOP" through command_queue anymore, since that queue
            # is reused across reconnects and a stray unconsumed sentinel
            # left behind by a race here would otherwise be picked up by
            # the *next* worker's loop and kill it immediately.
            self.worker.stop()
            self.worker = None

        if self.remote_server:
            self.remote_server.stop()
            self.remote_server = None

    def _schedule_reconnect(self):
        if self._reconnect_job is not None:
            return

        log("warning", f"Mixer disconnected - retrying in "
            f"{self.RECONNECT_DELAY_SECONDS}s")

        self._reconnect_at = time.monotonic() + self.RECONNECT_DELAY_SECONDS

        self._reconnect_job = self.root.after(
            self.RECONNECT_DELAY_SECONDS * 1000, self._attempt_reconnect
        )

        # Set last: _session_active() reads _reconnect_job, so the button
        # only flips to "Disconnect" once the retry is genuinely pending.
        self._set_status_phase("reconnecting")

    def _attempt_reconnect(self):
        self._reconnect_job = None
        # user_initiated=False so the failure reason survives into the
        # next attempt, ready to be shown again if that one fails too.
        self.disconnect(user_initiated=False)
        self.connect()

    def open_presets_window(self):
        build, fill, attribute = self._built_pages()["Presets"]
        page = self._open_page(
            "Presets", build=build, fill=fill,
            sections=[(name, self._show_presets_section)
                      for name in PresetsWindow.SECTIONS]
        )

        if page is not None:
            setattr(self, attribute, page)

    def _console_aux_name(self, index):
        """An aux's name as the connected console has it, or None."""
        worker = self.worker
        key = f"/Aux_Outputs/{index}/Buss_Trim/name"

        if worker is None or key not in worker.cache:
            return None

        return worker.cache[key][0]

    def _show_presets_section(self, name):
        # The page's owner is in place by now: _open_page builds it before
        # it lists the sections, which is what selects the first one.
        self._page[2].show_section(name)
        self._mark_section(name)
    def open_phones_window(self):
        self._open_built_page("Phone List")
    def connected_phones(self):
        """Rows for the Phone List window, or nothing if no server is up.

        Guarded here rather than in the window: the remote server only
        exists between connect() and disconnect(), and the window outlives
        both.
        """
        if self.remote_server is None:
            return []

        return self.remote_server.client_list()

    def kick_phone(self, client_id):
        """Drops one connected phone, named by its client_list() id."""
        if self.remote_server is None:
            return False

        return self.remote_server.kick_client(client_id)

    def open_chat_window(self):
        if self.chat_window is not None and self.chat_window.window.winfo_exists():
            self.chat_window.show()
            return

        def closed():
            self.chat_window = None

        self.chat_window = ChatWindow(
            self.root, self.chat_log, on_send=self.send_tech_chat,
            on_closed=closed, get_name=self.tech_name,
        )
        self._refresh_chat()

    def tech_name(self):
        """The name the desktop chats under on the live snapshot. Read
        from the phone server's thread too, hence .get: reload_settings
        empties the dict for a moment."""
        worker = self.worker
        snapshot = worker.snapshot_name if worker is not None else None
        return tech_name_for(
            self.settings.get("tech_name") or normalize_tech_names(None),
            snapshot
        )

    def send_tech_chat(self, text):
        """The operator's message: kept, and sent to every phone if the
        server is up."""
        message = self.chat_log.add(KIND_TECH, text, name=self.tech_name())

        if self.remote_server is not None:
            self.remote_server.send_tech_chat(message)

    def _chat_in_view(self):
        """Whether the Chat window is open and the one being typed in -
        when it is, a new message needs no notice of its own."""
        if self.chat_window is None or not self.chat_window.window.winfo_exists():
            return False
        try:
            focus = self.root.focus_get()
        except (KeyError, tk.TclError):
            return False
        return focus is not None and focus.winfo_toplevel() is self.chat_window.window

    def _notify_chat(self):
        """Raises a ChatToast for what phones have said since the last
        one. The desk's own messages need none, and an SOS has its own
        window."""
        fresh = self.chat_log.messages(after_id=self.chat_notified_id)
        if not fresh:
            return

        self.chat_notified_id = fresh[-1]["id"]
        from_phones = [m for m in fresh if m["kind"] == KIND_USER]

        if not from_phones or self._chat_in_view():
            return

        if self.chat_toast is None:
            # Linux desktops get their own notifications: under Wayland a
            # Tk window cannot come up over other apps.
            if DesktopNotifier.available():
                self.chat_toast = DesktopNotifier(on_open=self.open_chat_window)
            else:
                self.chat_toast = ChatToast(self.root, on_open=self.open_chat_window)
        self.chat_toast.notify(from_phones)
        self.root.bell()

    def _refresh_chat(self):
        """Catches the open Chat window up, or counts what phones have
        said since it was last open onto the sidebar's Chat button."""
        self._notify_chat()
        if self.chat_toast is not None and hasattr(self.chat_toast, "poll"):
            self.chat_toast.poll()
        newest = self.chat_log.messages(after_id=self.chat_seen_id)

        if self.chat_window is not None and self.chat_window.window.winfo_exists():
            self.chat_window.refresh()
            if newest:
                self.chat_seen_id = newest[-1]["id"]
            unread = 0
        else:
            unread = sum(1 for m in newest if m["kind"] != KIND_TECH)

        label = f"Chat ({unread})" if unread else "Chat"
        if label != self._chat_badge_shown:
            self._chat_badge_shown = label
            self.chat_button.configure(text=label)

    def open_logs_window(self):
        self._open_built_page("Logs")
    def open_about_window(self):
        self._open_built_page("About")
    def _start_update_check(self):
        """Asks GitHub once, a few seconds after launch, whether there's a
        newer release - and does nothing else with the answer but note it.

        Nothing is ever downloaded or installed without the operator
        pressing Update in the About window. This only exists so they find
        out an update exists without having to go looking.
        """
        def worker():
            self.message_queue.put(("update_check", check_for_update(VERSION)))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_update_result(self, result):
        self.latest_update = result

        if result["error"]:
            log("debug", f"Update check failed: {result['error']}")

        self.about_button.configure(
            text=self.ABOUT_UPDATE_LABEL if result["available"] else "About"
        )

        # The About window may already be open and showing an empty status
        # line when this lands - it is opened on demand, not after the
        # check.
        if self.about_window and self.about_window.window.winfo_exists():
            self.about_window.set_result(result)

    def server_details(self):
        """Live server facts for the About window.

        Handed over as a bound method (not a snapshot dict) so the window
        can re-read it whenever it's reopened or refreshed - phones join
        and drop while the app stays up.

        "clients" is what the support block shows; "mixer_connected" is
        not displayed at all, it is only what the update confirmation asks
        before warning that installing will drop the console connection.
        """
        worker = self.worker

        return {
            "clients": self.remote_server.client_count() if self.remote_server else 0,
            "mixer_connected": worker is not None and worker.is_alive() and worker.loaded,
        }

    def startup_options(self):
        """State of the two startup switches, for Settings > General.

        Launch on Startup is read back from the desktop's login list
        rather than from our settings file: that list is where the setting
        actually lives, and it can be changed from outside this app (by
        the operator's own startup-apps screen, or by a reinstall). Connect
        on Launch is ours alone, so it comes from the settings.
        """
        return {
            "launch_on_startup": autostart.is_enabled(),
            "connect_on_launch": bool(self.settings.get("connect_on_launch")),
        }

    def set_startup_option(self, key, value):
        """Applies one startup switch. Returns an error string, or None.

        The error is handed back rather than raised or shown here: the
        Startup section is what has a place to put it, right under the switch
        it belongs to.
        """
        if key == "launch_on_startup":
            try:
                autostart.set_enabled(value)
            except autostart.AutostartError as ex:
                verb = "add" if value else "remove"
                return f"Could not {verb} the startup entry: {ex}"

            return None

        self.settings[key] = bool(value)
        self.save_settings()
        log("info", f"{key} set to {bool(value)}")
        return None

    def _connect_on_launch(self):
        """The Connect on Launch switch, fired once a short while after
        the window is up.

        Checked again here rather than only at schedule time, and skipped
        if anything is already running: the operator may well have hit
        Connect themselves in the second it took to get here.
        """
        if not self.settings.get("connect_on_launch"):
            return

        if self.worker is not None:
            return

        log("info", "Connect on Launch - connecting to the mixer")
        self.connect()

    def open_backup_window(self):
        self._open_built_page("Backup")
    def open_show_backup_window(self):
        self._open_built_page("Mixer Backup")
    def open_copy_to_window(self):
        self._open_built_page("Copy To")
    def open_analyzer_window(self):
        self._open_built_page("Analyzer")
    def on_backup_restored(self, keys):
        if "settings" in keys:
            self.reload_settings()

        if "users" in keys and self.access_panel is not None:
            self.access_panel.refresh_list()

        if "startup" in keys or "settings" in keys:
            # Launch on Startup (put back in the login list) and Connect
            # on Launch (in the settings) - both shown in General.
            self.startup_section.refresh()

        if "presets" in keys and \
                self.presets_window and self.presets_window.window.winfo_exists():
            self.presets_window.refresh_list()

    def reload_settings(self):
        # Mutated in place (not reassigned) so AuxPanel - which is handed
        # this same dict object rather than a getter - stays in sync too;
        # replacing self.settings outright would leave the Aux tab mutating
        # a now-orphaned dict that save_settings() no longer serializes.
        fresh = self.load_settings()
        capture_before = (bool(self.settings.get("digico_capture")),
                          bool(self.settings.get("digico_capture_control")))
        self.settings.clear()
        self.settings.update(fresh)

        self.ip_entry.delete(0, tk.END)
        self.ip_entry.insert(0, self.settings["mixer_ip"])

        self.send_port_entry.delete(0, tk.END)
        self.send_port_entry.insert(0, self.settings["send_port"])

        self.recv_port_entry.delete(0, tk.END)
        self.recv_port_entry.insert(0, self.settings["recv_port"])

        self.remote_port_entry.delete(0, tk.END)
        self.remote_port_entry.insert(0, self.settings["remote_port"])

        for entry, key in ((self.ip2_entry, "mixer2_ip"),
                           (self.send_port2_entry, "send_port2"),
                           (self.recv_port2_entry, "recv_port2")):
            entry.state(["!disabled"])
            entry.delete(0, tk.END)
            entry.insert(0, self.settings.get(key, ""))
        self.mixer2_var.set(bool(self.settings.get("mixer2_enabled")))
        self.link_mode_combo.set(
            LINK_MODES.get(self.settings.get("link_mode"),
                           LINK_MODES[LINK_FAILOVER])
        )

        # Cleared first so the restored settings win over whatever the
        # dropdowns happen to be showing.
        self.mixer_nic_combo.set("")
        self.mixer2_nic_combo.set("")
        self.remote_nic_combo.set("")
        self._refresh_nic_choices()
        self._update_mixer2_widgets()

        # The Aux tab picks up the restored hidden_auxes via the rebuild
        # this performs.
        self._recolor_widgets()
        self.aux_panel.refresh_aux_list()

        # Otherwise the Backup page goes on listing - and writing new
        # backups to - the old folder until the next launch, while the
        # restored settings already name the new one.
        self.backup_store.set_backups_dir(self.settings.get("backup_dir"))

        # The two capture switches, and the mode they put CLMix in -
        # re-applied only if the restore actually changed them, since
        # re-entering the mode replaces a running capture with a fresh one.
        capture = bool(self.settings.get("digico_capture"))
        control = bool(self.settings.get("digico_capture_control"))
        self.capture_control_var.set(control)

        if (capture, control) != capture_before:
            self._stop_capture()
            self._set_digico_mode(capture)

        self.companion_panel.reload()
        self._apply_companion(restart=True)

        self.sos_section.refresh()
        self.chat_name_section.refresh()
        self._refresh_chat_name()

        self.voice_section.refresh()
        self.voice_section.to_chat_var.set(
            bool(self.settings.get("voice_to_chat")))
        self._apply_voice()

        # Restarts it on the restored port, or stops it - and refreshes
        # its Settings box.
        self._apply_live_web()

    def _apply_companion(self, restart=False):
        """Start, reconfigure or stop the Companion bridge to match
        settings["companion"]. restart replaces a running bridge - needed
        when the listening port changes, since a socket keeps its port."""
        config = normalize_settings(self.settings.get("companion"))
        self.settings["companion"] = config
        bridge = self.companion_bridge
        # Read before a restart drops the old bridge - handed to the new
        # one below.
        previous_learned = bridge.learned_ip if bridge is not None else None

        if bridge is not None and (restart or not config["enabled"]
                                   or bridge.listen_port != config["listen_port"]):
            self._stop_companion()
            bridge = None

        if not config["enabled"]:
            self._companion_error = None
            return

        if bridge is not None:
            bridge.configure(config)
            return

        # Every adapter, so a Companion on this same machine (127.0.0.1)
        # reaches it as well as one across the network. Companion IP in
        # its settings is what narrows who is listened to.
        # Where Companion was last heard from - by the bridge this one
        # replaces, else on an earlier launch - so it is probed straight
        # away instead of showing nothing until it next speaks.
        learned = previous_learned \
            or self.settings.get("companion_last_ip") or None
        bridge = CompanionBridge(config, self.command_queue,
                                 lambda: self.worker, learned_ip=learned)

        try:
            bridge.start()
        except OSError as ex:
            log("error", f"Companion bridge could not start on port "
                f"{config['listen_port']}: {ex}")
            self._companion_error = str(ex)
            return

        self._companion_error = None
        self.companion_bridge = bridge

        if self.worker is not None:
            self.worker.companion = bridge

    def _stop_companion(self):
        # Detached first, so the worker stops handing it datagrams.
        if self.worker is not None:
            self.worker.companion = None

        if self.companion_bridge is not None:
            self.companion_bridge.stop()
            self.companion_bridge = None

    def _on_capture_toggled(self):
        self._set_digico_mode(self.capture_var.get())

    def _on_capture_control_toggled(self):
        """The "keep CLMix usable" switch, flipped at any time.

        Only means anything while a capture is running, but it is set
        before one starts as often as during, so it saves either way and
        re-applies the mode when there is one to re-apply.
        """
        self.settings["digico_capture_control"] = self.capture_control_var.get()
        self.save_settings()

        if self.settings.get("digico_capture"):
            # The bridge decides at construction whether it serves the
            # app's meters, so a running one has to be replaced rather
            # than reconfigured. That starts a fresh capture file, which
            # is honest: what the log means either side of the switch is
            # not the same thing.
            self._stop_capture()
            self._set_digico_mode(True)

    def _capture_allows_control(self):
        return bool(self.settings.get("digico_capture_control"))

    def _set_digico_mode(self, enabled):
        """Enter or leave DiGiCo App mode, mid-session included.

        By default CLMix is nothing but the bridge while this is on: the
        mixer view is covered and inert, every phone is sent away with
        the reason and refused until it ends, and the worker drops
        anything CLMix itself tries to send (see
        MixerWorker.bridge_only) - so nobody can move the desk
        underneath a capture, from here or a phone, and the capture
        holds the app's traffic rather than a mix of both.

        With "Keep CLMix usable" on, none of that lockdown applies and
        only the meters are given up (MixerWorker.suspend_meters), that
        being the one thing the console genuinely cannot share. CLMix's
        own traffic is still recorded, tagged CLMIX->MIXER, so a capture
        taken this way is still readable - it just has two clients in it.

        Leaving the mode puts everything back and re-reads what is on
        screen, since the app will have been changing things throughout.
        """
        self.capture_var.set(enabled)
        self.settings["digico_capture"] = enabled
        self.save_settings()
        self._capture_error = None

        control = self._capture_allows_control()
        locked = enabled and not control

        log("info", f"DiGiCo App mode {'on' if enabled else 'off'}"
                    + (" (CLMix still usable)" if enabled and control else ""))

        self._show_digico_overlay(locked)
        self._refresh_capture_banner()

        if self.remote_server is not None:
            self.remote_server.locked_reason = \
                self.DIGICO_MODE_MESSAGE if locked else None

        worker = self.worker
        if worker is None or not worker.is_alive():
            return

        worker.apply_capture_mode(enabled, control)

        if enabled:
            if worker.loaded:
                self._start_capture()
        else:
            self._stop_capture()

            if worker.loaded:
                # Queries level, send_on and (stereo) pan for the strips
                # on screen - the app may have moved any of them.
                self.aux_panel.on_aux_selected()

    def _build_digico_overlay(self, section):
        """The cover over the mixer view in DiGiCo App mode.

        Placed over the section rather than disabling each control: the
        strips are canvas-drawn and have no disabled state, and a cover
        cannot miss one that gets added later. Built once, shown and
        hidden with place()/place_forget().
        """
        self.digico_overlay = ttk.Frame(section, style="Section.TFrame")

        box = ttk.Frame(self.digico_overlay, style="Section.TFrame")
        box.place(relx=0.5, rely=0.45, anchor="center")

        # Plain tk.Labels, colored by hand - see configure_section_styles
        # for why a ttk.Label cannot sit on the section background.
        self.digico_overlay_labels = [
            tk.Label(box, text="DiGiCo App Mode",
                     font=("TkDefaultFont", 16, "bold")),
            tk.Label(
                box,
                text="CLMix is acting only as a bridge for the official "
                     "DiGiCo app and recording its traffic. The mixer "
                     "controls here and on phones are locked until this "
                     "mode is turned off.",
                wraplength=460, justify="center"
            ),
            tk.Label(box, text="", wraplength=460, justify="center"),
        ]
        self.digico_overlay_status = self.digico_overlay_labels[-1]

        for label, pady in zip(self.digico_overlay_labels, (0, 10, 12)):
            label.pack(pady=(pady, 0))

        self._recolor_digico_overlay()

        ttk.Button(
            box, text="Turn Off DiGiCo App Mode",
            command=lambda: self._set_digico_mode(False)
        ).pack(pady=(18, 0))

    def _recolor_digico_overlay(self):
        for label in self.digico_overlay_labels:
            label.configure(bg=section_bg(self.root), fg=panel_fg(self.root))

    def _show_digico_overlay(self, shown):
        if shown:
            self.digico_overlay.place(x=0, y=0, relwidth=1, relheight=1)
            # Above the strips, which the panel may have rebuilt since.
            self.digico_overlay.lift()
        else:
            self.digico_overlay.place_forget()

    def _start_capture(self):
        worker = self.worker

        if self.capture_bridge is not None or worker is None:
            return

        # Only when CLMix is still driving the desk can it own the
        # console's meter table, and only then is there a subscription to
        # serve the app from. In the locked mode CLMix sends nothing, so
        # the app subscribes to the console itself as it always did.
        serving = self._capture_allows_control()

        bridge = DigicoAppBridge(
            worker.mixer_ip, worker.send_port, worker.recv_port,
            mixer_bind_ip=worker.bind_ip,
            listen_ip=self.settings.get("remote_bind_ip") or None,
            serve_meters=worker.set_app_meters if serving else None,
            console_meters=(lambda: worker.meter_addresses) if serving else None,
        )

        try:
            bridge.start()
        except OSError as ex:
            log("error", f"DiGiCo App Capture could not start: {ex}")
            self._capture_error = str(ex)
            return

        self._capture_error = None
        self.capture_bridge = bridge
        worker.bridge = bridge

    def _stop_capture(self):
        # Detached from the worker first, so it stops handing datagrams
        # to a bridge that is in the middle of closing its sockets.
        if self.worker is not None:
            self.worker.bridge = None

        if self.capture_bridge is not None:
            self.capture_bridge.stop()
            self.capture_bridge = None

    def _open_capture_folder(self):
        try:
            CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as ex:
            log("error", f"Could not create {CAPTURE_DIR}: {ex}")
            return

        open_folder(CAPTURE_DIR)

    def _capture_status_text(self):
        if not self.settings.get("digico_capture"):
            return "Off."

        if self._capture_error:
            return f"Could not start: {self._capture_error}"

        bridge = self.capture_bridge

        if bridge is None:
            return "On - starts once CLMix is connected to the console."

        apps = bridge.connected_apps()
        where = f"{bridge.listen_ip or 'all adapters'}:{bridge.send_port}"
        file_name = bridge.capture_path.name

        if not apps:
            announced = ", ".join(ip for ip, _ in bridge.beacon_targets) \
                or "no adapter"
            return (f"Waiting for the DiGiCo app on {where}, announced on "
                    f"{announced}. Recording to {file_name}.")

        return (f"Relaying for {', '.join(apps)} - "
                f"{bridge.packets_from_app} datagrams from the app, "
                f"{bridge.packets_to_app} to it. Recording to {file_name}.")

    def _refresh_capture_banner(self):
        """Show or hide the info bar's note about a running capture."""
        if self.settings.get("digico_capture") and self._capture_allows_control():
            self.capture_banner.pack(side="left")
        else:
            self.capture_banner.pack_forget()

    def _refresh_capture_status(self):
        text = self._capture_status_text()

        if text != self._capture_status_shown:
            self._capture_status_shown = text
            self.capture_status_label.config(text=text)
            self.digico_overlay_status.config(text=text)

    def show_sos(self, sos):
        """A phone's SOS: one window per account, updated in place when the
        same person asks again rather than stacking another."""
        user = sos["user"]
        window = self.sos_windows.get(user)

        if window is not None and window.window.winfo_exists():
            window.update(sos)
            return

        def closed(by_phone):
            window = self.sos_windows.pop(user, None)
            # "Got it" here clears it on every sound tech's phone too; a
            # clear from a phone has already done that.
            if not by_phone and window is not None and self.remote_server:
                self.remote_server.clear_sos(window.alert_id, self.tech_name())

        self.sos_windows[user] = SosWindow(self.root, sos, on_closed=closed)

    def clear_sos_window(self, alert_id, by):
        """An SOS cleared from a sound tech's phone: its window goes, and
        the log says who dealt with it."""
        for window in list(self.sos_windows.values()):
            if window.alert_id == alert_id and window.window.winfo_exists():
                window.close(by_phone=True)
        log("info", f"SOS cleared by {by}")

    def process_messages(self):

        while not self.message_queue.empty():

            msg_type, value = self.message_queue.get()

            if msg_type == "status":
                self._apply_mixer_status(value)

            elif msg_type == "snapshot":
                number, name = value
                self._set_snapshot_text(f"Snapshot: {name or f'#{number}'}")
                self._refresh_chat_name()
                if name and name != self._voice_snapshot:
                    self._voice_snapshot = name
                    self._apply_voice()
                    self.voice_section.refresh_model_status()

            elif msg_type == "message":
                log("debug", value)

            elif msg_type == "update_check":
                self._apply_update_result(value)

            elif msg_type == "sos":
                self.show_sos(value)

            elif msg_type == "sos_cleared":
                self.clear_sos_window(*value)

            elif msg_type == "user_renamed":
                self._follow_user_rename(*value)

        self._refresh_chat()

        # A phone saving, sharing or deleting a preset changes the store
        # from the server's thread; the open Presets page catches up here.
        if self.presets_window and self.presets_window.window.winfo_exists() \
                and self.presets_window.seen_revision != self.preset_store.revision:
            self.presets_window.refresh_list()

        # A phone editing its own profile changes the accounts from the
        # server's thread; the Accounts tab catches up here.
        panel = getattr(self, "access_panel", None)
        if panel is not None and panel.seen_revision != self.user_store.revision:
            panel.refresh_list()

        self._refresh_capture_status()
        self._refresh_capture_view()

        if self.companion_panel is not None:
            self.companion_panel.refresh()

        bridge = self.companion_bridge
        if bridge is not None and bridge.learned_ip and \
                bridge.learned_ip != self.settings.get("companion_last_ip"):
            # Remembered for the next launch - see _apply_companion.
            self.settings["companion_last_ip"] = bridge.learned_ip
            self.save_settings()

        if self.live_web_server is not None:
            self.live_feed.pump()

        self.root.after(100, self.process_messages)

    def _failure_notice(self, value):
        """Why the last attempt ended, phrased for the status line."""
        if value.startswith("Error"):
            # Carries the exception text - a bound port, a bad address -
            # which is more use than any wording of our own.
            return value

        if self._was_loaded:
            return "Connection lost"

        # Never finished loading, so the mixer never answered: either
        # nothing is at that address or it is not reachable. The worker
        # gives up on it after HEARTBEAT_TIMEOUT_SECONDS.
        return "Connection failed"

    def _apply_mixer_status(self, value):
        resynced = value == "Loaded" and self._resyncing
        if value != "Resyncing":
            self._resyncing = False

        if value == "Resyncing":
            self._resyncing = True
            self._set_status_phase("loading")
        elif value == "Connecting":
            self._set_status_phase("connecting")
        elif value == "Connected":
            # Socket is up; the boot sequence is now pulling parameters,
            # and worker.loading_stage names whichever one is in flight.
            self._set_status_phase("loading")
        elif value == "Loaded":
            self._was_loaded = True
            self._failure_reason = None
            self._set_status_phase("ready")

        if value == "Disconnected" or value.startswith("Error"):
            # First reason wins. A worker that dies on an exception
            # reports it and then still reports "Disconnected" on its way
            # out, and the generic follow-up must not overwrite the
            # specific cause the operator actually needs to see.
            if self._failure_reason is None:
                self._failure_reason = self._failure_notice(value)
            self._set_snapshot_text("Snapshot: --")
            self.aux_panel.on_mixer_disconnected()
            self._stop_capture()

            if self.worker is not None:
                # The worker thread exited on its own (heartbeat timeout
                # or a socket error) rather than via an explicit
                # disconnect() call - clear the stale reference so
                # connect() (guarded by "self.worker is not None") isn't
                # blocked from starting a new one.
                self.worker = None

                if self.remote_server:
                    self.remote_server.stop()
                    self.remote_server = None

            if self._user_disconnected:
                self._set_status_phase("idle")
            else:
                # Sets the phase to "reconnecting" itself, once the retry
                # is actually scheduled.
                self._schedule_reconnect()

        if resynced:
            self.aux_panel.on_mixer_resynced(self.worker)
        elif value == "Loaded":
            self.aux_panel.on_mixer_loaded(self.worker)

            if self.settings.get("digico_capture"):
                self._start_capture()

    def run(self):
        self.root.mainloop()

    def on_close(self):
        if self.chat_toast is not None:
            self.chat_toast.close()
        self.disconnect()
        self._stop_companion()
        if self.live_web_server is not None:
            self.live_web_server.stop()
            self.live_web_server = None
        self.voice_engine.stop()
        self.root.destroy()


if __name__ == "__main__":
    app = MainWindow()
    app.run()
