# CLMix Android — Changelog

Versions here are the phone app's own (`android/version.properties`), which
moves independently of the desktop app's `version.py`.

## 2.26.0

- **Easier sign-in.** The server you last used is picked for you as
  soon as it shows up, with the cursor in Password - for most logins
  that's just your password and Go. If only one server is on the
  network, it's picked for you too.
- **Your password manager can fill the login.** Username and password
  are now recognised by password managers.
- **Enter an address any time.** "Enter address manually" is always
  there, with no wait for a search to finish first, and takes one
  field: an address on its own, or address:port. A server you typed in
  by hand opens filled in next time.
- **Clearer login screen.** A Connect heading; the list now says
  whether it's still looking or found nothing, and what to check; each
  server shows its address and which one you used last; greyed-out
  fields say why; and a missing field is pointed out under the field
  itself.
- **Errors stay readable.** When the server can't be reached, the
  message says which address was tried and what to check, and stays
  until you try again.
- **Cancel a login** that is taking too long.
- **A tap on success.** The phone gives a short vibration when you're
  connected.
- **Staying signed in works for typed-in servers too.**

## 2.25.0

- **Delete a bank.** While editing banks, a bin sits beside Rename:
  hold a bank, drag it onto the bin, and confirm. Only the bank goes -
  the channels in it and their mix are not touched. Deleting the bank
  you're on moves you to your first remaining bank.

## 2.24.0

- **Feedback.** A new Feedback button in the side menu sends a bug
  report, feature request or other feedback straight to the developer.
  It's anonymous: no name, account or device id is sent, and diagnostics
  go only if you tick the box, which shows exactly what they are. It
  works without the mixer server, and with no internet it keeps your
  feedback and sends it once you're back online.

## 2.23.1

- **Channel setup fits in landscape.** The sheet with gain, trim and
  delay is rearranged when the phone is on its side: name and polarity
  on one row, Main and ALT with the meter on the left, delay on the
  right - nothing cut off. Turning the phone with the sheet open
  switches it over.

## 2.23.0

Needs desktop 1.30.0 or later for output meters and Voice to Text; with
an older one these strips simply stay without a meter.

- **Voice to Text in the chat.** When the desktop listens to your mic
  channel, what you say shows up in the chat under your name, marked
  with the channel it came in on. Song-section words such as Chorus,
  Bridge and Verse 2 are highlighted in the colours the sound engineer
  picked. Older apps show these messages as ordinary text.
- **Strips sit where the mixer has them.** Empty faders on a bank show
  as gaps in Mixer Control, so strips you separate on the desk stay
  separated.
- **DCA and multi faders run the full height** of the strip, since
  those strips have no EQ, dynamics or inserts.
- **Rename multis, DCAs and buses.** Tap the name of any strip that
  isn't an input to rename it on the mixer. Multitrack returns show
  with their fader, Mute and name.
- **EQ, dynamics and Hard Mute on the Master** - and on every group, aux
  and matrix strip in Mixer Control. The EQ screen shows a bus's eight
  bands (no high- or low-pass on a bus), the Dynamics screen works as on
  an input, HARD MUTE sits where an input's pan button is, and INS A /
  INS B switch the bus's inserts in and out with a tap.
- **Meters on Master, group, aux and matrix strips** in Mixer Control,
  two bars on a stereo bus such as the master. DCAs have no meter on the
  console, so their strips still show none.
- The demo's DCA bank now opens, with a metered stereo master.
- A bank with nothing Mixer Control can show is read out as "no strips"
  rather than "no input channels".

## 2.22.0

Needs desktop 1.29.0 or later for the new Mixer Control controls, SOS
alerts and the Leader badge; older desktops simply don't offer them.

- **DCA and Master faders.** Banks of DCAs, groups (the master among
  them), auxes and matrices are no longer dimmed in Mixer Control: each
  strip has its fader and Mute, under its own label ("DCA 3", "GRP 1").
- **Inserts.** INS A and INS B under each strip's dynamics, lit while
  that insert is in. Each opens its own sheet: in/out, 48V, PAD and the
  return's gain on a dial with a box to type into.
- **Channel delay** on the channel input sheet, under Trim: a Delay
  on/off button, the time in ms and the fine trim in samples, each on a
  dial with a box to type into.
- **SOS alerts for sound techs.** Accounts with Mixer Control get a red
  SOS card on whatever screen they are on when a performer presses SOS,
  until a sound tech clears it - here, on another phone, or with "Got it"
  on the desktop. Clearing it anywhere clears it everywhere.
- **Leader badge.** A snapshot's Leader signs chat messages with a
  "★ Leader" badge, and picks its colour on their Profile screen.
- **Landscape Mixer Control.** The top bar folds into a sidebar on the
  camera side - menu, Chat, BANK and Fine - as on the AUX screen, and
  each strip's EQ, dynamics and insert buttons move beside the fader so
  the fader keeps its full length.
- **Chat on Mixer Control**, in the menu and on the landscape sidebar.
- **Server Syncing** is a cleaner card, and stays up until the new info
  has actually arrived. Mixer Control stays on Mixer Control through a
  resync; an aux mixer goes back to the AUX list.
- Fixed: turning the AUX screen on its side could close the app.

## 2.20.0

Bank layers and the snapshot name on Mixer Control need desktop 1.27.0
or later; with an older desktop the banks show as one plain list.

- **Mixer Control opens first.** The AUX Only / Mixer Control choice
  screen is gone. If your account has Mixer Control you land straight on
  it after logging in; everyone else goes to the aux list as before.
- **New side menu.** Mixer Control accounts get Channels and AUX buttons
  at the top of the menu, under your profile, with the screen you're on
  highlighted. Log Out sits on its own at the bottom.
- **Slide between screens.** Mixer Control and the aux screens slide
  sideways into each other. Back from the aux list takes you to Mixer
  Control.
- **Banks by layer.** Mixer Control lists every bank under Layer 1,
  Layer 2 and so on, laid out as on the mixer. Banks with no input
  channels are dimmed and can't be picked.
- **The bank panel floats** over the channel strips instead of pushing
  them down.
- **Snapshot name.** The current snapshot is shown along the bottom of
  both mixer screens.
- **Tablet layout.** On large tablets, banks are always shown in a box in
  the middle of the top bar, and landscape uses the full layout with the
  menu docked on the left.
- If you leave the app unused for over an hour, you'll be asked for your
  password again.
- Rotating the login screen from landscape to portrait no longer cuts
  off the top of the Discovered box.

## 2.19.0

Bank editing works with desktop 1.15.0 or later and needs an account with
the personalization permission. Active users need desktop 1.26.0 or
later; with an older desktop the aux lists show no names.

- **See who is on each aux.** The aux list, and the aux sheet on the
  mixer screen, show the names of everyone who has that aux open right
  now, to the right of its name. You show as "You".
- **Edit your banks right on the mixer screen.** Open the bank panel and
  tap the pencil at its bottom right. A **+** appears at the end of your
  banks: tap it, type a name, and the new bank is made and opened. Leave
  the name empty and no bank is made.
- **Add channels from the strips.** While editing, a **+** strip sits at
  the start of the channels. Tap it and a list of every channel slides
  up; tick or untick channels to add them to the bank or take them out.
- **Drag to reorder.** While editing, hold a bank or a channel strip and
  drag it to a new place. A line shows where it will go when you let
  go. Faders don't move while editing, so nothing changes in your mix.
  Tap the tick to finish.
- **Rename a bank.** While editing, a Rename button sits beside the tick
  and renames the bank you're on.
- Channels in a bank now stay in the order you put them in.
- Opening the app with the desktop off, or on another network, no longer
  shows "Can't Reach Server". It waits until it finds the desktop you were
  logged in to, then reconnects on its own.
- **Custom Banks is gone from the menu.** Making, filling, renaming and
  reordering banks now all happen in the bank panel's edit mode. Removing
  a bank and resetting to the mixer's banks are no longer available on
  the phone.

## 2.18.0

Needs desktop 1.25.0 or later; with an older desktop the menu has no
profile header.

- **Your profile.** The top of the side menu now shows your profile
  picture in a circle (a person figure until you add one) and your name,
  or your username if no first or last name is set. Tap it to open your
  profile, where you can change your photo, first name, last name,
  username and password. Changing the username or password asks for
  your current password. Your presets and chat messages follow you to a
  new username, and a new password signs your account out on your other
  phones.
- **Pictures in the chat.** Each message shows its sender's profile
  picture beside the bubble: everyone else's on the left, yours on the
  right, and a headset for the sound engineer. A new photo shows up in
  the chat on every phone straight away.

## 2.17.0

Needs desktop 1.24.0 or later for SOS and Chat; with an older desktop the
SOS button says the computer needs updating and Chat stays empty.

- **SOS button.** A red SOS button now sits beside the menu button on the
  mixer screen. Tap it and choose DEAD BATTERY, AUX NOT WORKING or NEED
  ASSISTANCE, and the sound engineer's computer pops up an SOS window
  saying what you need and who you are. The app says whether the SOS
  went through. The SOS options are now large buttons in the middle of
  the screen.
- **Chat.** A new Chat button in the mixer screen's menu opens a chat
  everyone shares. Messages show the sender's name; the sound engineer's
  come from "Sound Tech" in a bubble of their own colour, and every SOS
  shows up in red. A message from the sound engineer pops up briefly
  even when the chat is closed.
- **Clearer cross-aux warning.** Loading a preset made for a different aux
  now asks to **Proceed** or **Cancel**.

## 2.16.0

Needs desktop 1.23.0 or later; with an older desktop, usernames are shown
and Load lists only the current aux's presets, as before.

- **Names instead of usernames.** Accounts can now have a first and last
  name, set on the desktop. Where one is set, the share list and the
  "Owner:" and "Shared with" lines under presets show it instead of the
  username.
- **Presets from every aux.** Load lists every preset you can see, the
  current aux's first, and each row says which aux it was made for.
  Loading one made for a different aux asks before it goes ahead.

## 2.15.1

- **Available on more devices.** The landscape-only EQ and Dynamics
  screens had made Google Play hide the app from devices that can't
  turn sideways. Landscape is now optional, so those devices get the
  app and its updates again.

## 2.15.0

Needs desktop 1.22.0 or later for the compressor's ratio and gain.

- **Dynamics 2 shows its mode.** Opened from a strip's GATE button, the
  Dynamics screen now shows Dynamics 2 alone, headed GATE, DUCKER or
  COMPRESSOR, whichever the desk is running, and switches over when the
  mode is changed on the desk.
- **Mode controls.** Gate and ducker: threshold, range, attack, hold and
  release. Compressor: threshold, ratio, attack, release and gain.
- **Curves follow the mode.** The graph and the strip's GATE button draw
  a ducker pulling the level down above its threshold, and a compressor
  bending it over.

## 2.14.0

Needs desktop 1.21.0 or later for private and shared presets.

- **Presets are private.** A preset you save is yours alone until you
  share it. The Load list shows "Owner: name" under presets other
  accounts have shared with you or made public.
- **Presets belong to their aux.** A preset loads back only onto the aux
  it was saved from. Save and Load both say which aux, and Load lists only
  that aux's presets. Presets saved before this load onto any aux.
- **Share presets.** Tap the ⋮ on one of your own presets to make it
  public, share it with particular accounts, or delete it.
- **Dark mode, always.** CLMix is now dark at all times, whatever the
  phone is set to. The light theme is gone, along with the sun/moon
  button on the login screen and the Dark mode switch in the menu.
- **Permissions badge always shows.** The gear on the login screen now
  carries a green tick whenever everything CLMix needs is allowed, or a
  red mark when something is missing, without having to tap it first.

## 2.13.0

Needs desktop 1.20.0 or later for the multiband and de-esser controls.

- **Dynamics 1 shows its mode.** The heading reads COMPRESSOR, MULTIBAND
  or DE-ESSER, whichever the desk is running.
- **Multiband controls.** LOW, MID and HIGH tabs, each with threshold,
  ratio, attack, release, gain and its own power button, and ALL for the
  overall threshold and gain and the two crossovers.
- **De-esser controls.** Threshold, ratio, attack, release, frequency and
  width. Frequency and width show the desk's raw 0-255 steps for now.
- **Power icon.** The section's IN button is now a power button.

## 2.12.1

- **Dynamics 1 has no gate.** Opened from a strip's COMP button, the
  Dynamics screen now shows Dynamics 1 alone - its compressor, multiband
  or de-esser settings - with no COMP/GATE switch and no gate on the
  graph. Opened from GATE it is unchanged.

## 2.12.0

Needs desktop 1.19.0 or later.

- **Server Syncing.** When the desktop resyncs with the console, the app
  goes back to the AUX Only / Mixer Control choice (or to the aux list,
  for an account without Mixer Control) and shows "Server Syncing" with
  a spinner until it is done. The aux list refreshes afterwards, so
  renamed auxes show their new names.

## 2.11.0

- **Permissions check.** A gear button beside the light/dark toggle on
  the login screen checks what CLMix needs from the phone. A green tick
  on it means everything is allowed; otherwise a tap asks for what is
  missing, or opens CLMix's page in Settings once the phone will no
  longer ask.

## 2.10.0

Mixer Control. Needs desktop 1.18.0 or later for EQ.

- **Channel EQ.** Every Mixer Control strip shows its channel's EQ curve
  in miniature under its name - greyed while the EQ is out. Tapping it opens the channel's
  EQ full screen, turned on its side: a graph of the curve across
  20 Hz-20 kHz with a handle for each of the four bands and for the high-
  and low-pass filters. Drag a band's handle to move its frequency and
  gain, pinch to change its Q, or pick it from the row of chips and turn
  its Freq, Gain and Q dials. Each band and filter can be switched on and
  off, and EQ IN switches the whole EQ in or out - while it is out the
  curve stays drawn in grey, so you can see what switching it back in
  would do.
- **Channel dynamics.** Under the EQ, each Mixer Control strip shows its
  compressor's curve over its gate's in miniature, each drawn in colour
  while that section is in and greyed while it is out.
  Tapping one opens the channel's Dynamics full screen on its side: a
  graph of level in against level out with both thresholds as handles to
  drag, an IN button, and five dials per section - compressor threshold,
  ratio, attack, release and makeup gain; gate threshold, range, attack,
  hold and release. A section the console is running in another mode
  (multiband, de-esser, duck) is named on screen; the mode itself is
  changed on the desk.
- **The meter moved up beside the channel name** on Mixer Control, as a
  slim bar running from the channel number down to the foot of the name,
  leaving the fader row to the fader.
  The aux screens keep it beside the fader.
- **The input sheet has a meter.** Opened from a channel's number or
  name, the sheet now shows that channel's meter down its right-hand
  side, beside the gain and trim dials it reflects.
- **Hard mute is gone** from the Mixer Control menu. Mute on that screen
  is the channel's own mute, nothing more.

## 2.9.0

The channel input sheet, on Mixer Control.

- **Only the live input can be adjusted.** With Main selected, the ALT
  column's 48V, Gain and Trim are greyed out and locked, and the other way
  round with ALT selected. Each column's Main / ALT button stays usable,
  since it is how to switch over. Nothing can be nudged by accident on an
  input the channel is not listening to.
- **Main is locked when nothing is patched to it.** A channel the console
  reports no main gain for gets its Main button and controls disabled,
  the same way ALT already was.
- **Gain and Trim can be typed in.** Tap the number box beside a dial,
  type the value and press Done. The dial jumps there, the value is
  clamped to the dial's range, and it reads back formatted - typing `0`
  shows `0.0`.
- **Gain dials turn more slowly** - a quarter of their old speed - so a
  head amp can be set without overshooting.
- **ALT works on a route sitting at 0 dB.** (Desktop 1.17.1.) The ALT
  button stayed locked on a patched ALT input whose gain was exactly 0 dB
  with 48V off, and locked again after switching back to Main.

## 2.6.0

Two corrections to the input stage, both from reading the console's own
parameter table rather than guessing at it.

### Polarity

- **Polarity no longer flattens a stereo channel.** Polarity is not an
  on/off switch on the console — a stereo channel has several inverted
  states, one per leg — and the app had been treating it as one. Tapping
  the button on such a channel wrote a different state than the one it was
  showing, quietly moving which leg was inverted. It now carries the
  console's own value, so switching polarity off and back on returns the
  channel to exactly where it was.

### Gain and Trim

- **Each dial sweeps its own range.** Gain and Trim shared one span,
  −40 to +60 dB, so that the two dials read alike. Gain does not go below
  −20 on the console, which left the bottom quarter of that dial doing
  nothing but snapping back; Trim stops at +40, which left the top doing
  the same. Gain now sweeps −20…+60 and Trim −40…+40, and every part of
  both dials reaches a value the console will keep.
- **The ranges come from the desktop app.** They arrive when the phone
  logs in rather than being built into this app, so a correction to them
  ships with the desktop instead of waiting on a store release.

## 2.5.1

Everything the console already knew but the phone did not: how loud each
channel is, whether it is stereo, whether this aux can pan, and whether
this account may mute. Plus a rework of how banks and auxes are chosen.

### Metering

- **Channel meters.** A post-fader meter beside every fader, on the
  console's own 0..-60 dB scale — deliberately not the fader's -150..+10,
  which is why it sits beside the fader rather than against its ruler.
  Same gradient and same ballistics as the desktop: the bar is always
  falling and each arriving sample pushes it back up.
- **Stereo channels meter as two bars.** A stereo channel draws two
  narrow bars, a mono channel one wide one, inside the same total width —
  so a strip never changes size depending on the console's configuration.
  Which is which comes from the console's channel modes; the right-hand
  meter address answers on mono channels too, so it cannot be inferred
  from the meter data itself.

### Aux and channel awareness

- **Pan is hidden on a mono aux.** A mono bus sums its sends to one leg,
  so panning into it does nothing. The console accepts and echoes the
  write regardless, which is exactly why the server has to say so rather
  than the app discovering it by trying.
- **Mute is hidden without permission.** Accounts denied mute no longer
  see a button whose only possible outcome is an error.
- **The live aux is obvious.** Its name shows at the bottom of the mixer
  screen, and it is highlighted in the aux list.

### Choosing a bank

- **The bank dropdown is gone**, along with its "Bank" label. In its
  place, a chevron beside *Fine* pulls down a panel of bank buttons —
  the whole set reachable in one press, with the live one filled in the
  accent colour. It opens with a 100 ms slide rather than snapping.
- **No more "All".** The app opens on the console's first bank. Every
  channel at once is a whole console's worth of strips, faders and meters
  for a phone that can show a dozen. A console reporting no banks at all
  still falls back to showing everything, so no one is left with an empty
  screen.

### Choosing an aux

- **Moved out of the side drawer to the bottom**, within thumb reach.
  The bar naming the live mix *is* the collapsed picker: tap it, or drag
  it up, and the aux list rises over the strips — floating above them
  like the pan sheet, so the faders keep their positions and their
  height while choosing.
- **Arrows either side of the name**, grey rather than accent so the name
  stays what the eye lands on. They turn with the drag rather than
  snapping at the end, and point the way the sheet will travel.
- **Opens on the mix you are on.** With a console's worth of auxes the
  live one is usually below the fold, so the list scrolls to it as the
  sheet starts to move — one row down, so it arrives with context rather
  than jammed against the top edge.

### Login

- **Enter submits.** Enter already moved from username to password; on
  the password field it now logs in. Routed through the same guard as the
  button, so hammering it cannot start a second attempt while one is in
  flight. Hardware and Bluetooth keyboards work too, and are filtered to
  the key-down so a single press does not submit twice.

### Channel strips

- **Narrower strips**, 118dp down to 76dp, so more of the console fits on
  screen at once - five full strips on a phone where three and a half
  fitted before. Most of that came from dead space rather than from the
  controls: the fader's touch band is far wider than the track drawn down
  the middle of it, and the strip was sized around the band.
- **The Mute button reads MUTE in both states.** It names the button
  rather than reporting the state - colour carries that, which reads
  faster across a row of strips than four characters on each, and stops
  the label changing width as it toggles.
- **The dB scale reads as a scale.** Labels below unity carry their sign
  (-5, -10 ... -60, -∞) - the ruler used to run 10, 5, 0, 5, 10 downward,
  the same "5" appearing twice with nothing to say which was which. The
  numbers are right-aligned so they all end against their tick line, and
  the lines now run all the way to the fader they point at.
- **The meter sits against its fader** instead of across a gap of dead
  space - the fader's touch band is far wider than the track drawn down
  the middle of it, and that width was holding the meter at arm's length.
- **Long channel names stack onto a second line** instead of running out
  of room. Both lines are reserved on every strip whether the name needs
  them or not: the fader takes whatever height is left, so letting the
  name grow only when it wraps would leave one strip's fader shorter than
  its neighbours' along the row.

### Landscape

- **The bars fold away when the phone is on its side**, leaving the whole
  screen to the strips - turned sideways the faders are short, and the
  top and bottom bars were costing most of what travel there was.
- **A floating eye button** in the bottom-right corner brings them back,
  and hides them again. It floats over the strips rather than reserving a
  row of its own, which would give back the space hiding the bars just
  freed, and lifts clear of the aux bar whenever that is showing so it is
  never half-buried behind the thing it dismisses. The icon shows what
  pressing it will do rather than what is currently on screen.
- Portrait is unchanged and never shows the button.

### Connection lifetime

- **The app lets go when the server does.** A socket that ends on its own
  - the server stopped, or the phone walked out of range of it - now
  tears the connection down properly, foreground service and notification
  included. Previously only the UI was told, so leaving the building with
  the app open left it sitting in the notification shade, apparently
  connected, until something happened to touch it.
- **A screen resuming onto a dead socket returns to login** rather than
  showing a grid of faders attached to nothing. The connection usually
  ends while the app is in the background, where there is no screen
  listening to hear about it.
- The foreground service now starts when the socket opens rather than
  when a connection is attempted, so an unreachable server never raises
  a notification it has to immediately withdraw.

### Fixed

- **The keyboard no longer covers the password field.** The login screen
  scrolls the focused field clear when the keyboard opens. This screen
  draws edge-to-edge, so the window never resizes for the keyboard and
  the ScrollView considered a field sitting behind it perfectly visible -
  the overlap is now worked out against the keyboard's own height
  instead.

- Channel strips measured against a stale height when the channel list
  resized, which pushed the Mute button off the bottom of the strip.

- **Login form no longer drops to the bottom after locking the phone.**
  Locking and unlocking on the login screen could leave the whole form
  pushed down, with a large blank gap under the logo.

### Compatibility

Nothing here requires a newer desktop. Against an older one, meters
simply do not move and pan/mute stay visible as they always were — the
new fields default to the previous behaviour when absent.
