# CLMix for iOS — Changelog

Versions here are this app's own (`MARKETING_VERSION` in
`ios/project.yml`), which moves independently of the desktop app's
`version.py`.

**Nothing in this file may name another mobile platform or the console's
brand and model.** Release notes are App Store metadata, and both are
ruled out there — see `ios/APP_STORE_LISTING.md` for which guidelines and
why. Write entries so they can be pasted straight into What's New.

## 1.21.0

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
- **No error at launch when the computer is off.** Picking up your
  last session now waits for the server to be there, and quietly
  leaves you at the login if it isn't.
- **Show your password** with the eye button in the password field.
- **Local network access off?** The server list now says so, with a
  button that takes you to the setting.
- **Demo moved** to a small button beside the settings gear.

## 1.20.0

- **Delete a bank.** While editing banks, a bin sits beside Rename:
  hold a bank, drag it onto the bin, and confirm. Only the bank goes -
  the channels in it and their mix are not touched. Deleting the bank
  you're on moves you to your first remaining bank.

## 1.19.0

- **Feedback.** A new Feedback button in the side menu sends a bug
  report, feature request or other feedback straight to the developer.
  It's anonymous: no name, account or device id is sent, and diagnostics
  go only if you turn them on, which shows exactly what they are. It
  works without the mixer server, and with no internet it keeps your
  feedback and sends it once you're back online.
- **iPad stays in landscape.** Turning the iPad upright no longer
  shrinks CLMix into the middle of the screen; it still turns with the
  iPad from one landscape side to the other.
- **New iPad login screen**, with the artwork beside a frosted Connect
  panel.

## 1.18.1

- **Channel setup fits in landscape.** The sheet with gain, trim and
  delay is rearranged when the phone is on its side: name and polarity
  on one row, Main and ALT with the meter on the left, delay on the
  right - no more scrolling to reach the Trim dials.

## 1.18.0

- **Voice to Text in the chat.** When the desktop listens to your mic
  channel, what you say shows up in the chat under your name, marked
  with the channel it came in on. Song-section words such as Chorus,
  Bridge and Verse 2 are highlighted in the colours the sound engineer
  picked.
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
  two bars on a stereo bus such as the master. DCAs have no meter, so
  their strips still show none.
- **The demo's DCA bank opens**, with a metered stereo master and four
  DCAs to ride.

## 1.17.0

- **DCA and Master faders.** Banks of DCAs, groups (the master among
  them), auxes and matrices now open in Mixer Control: each strip has its
  fader and Mute, under its own label ("DCA 3", "GRP 1").
- **Inserts.** INS A and INS B under each strip's dynamics, lit while
  that insert is in. Each opens its own sheet: in/out, 48V, PAD and the
  return's gain on a dial with a box to type into.
- **Channel delay** on the channel input sheet, under Trim: a Delay
  on/off button, the time in ms and the fine trim in samples.
- **SOS alerts for sound techs.** Accounts with Mixer Control get a red
  SOS card over every screen when a performer presses SOS, until a sound
  tech clears it. Clearing it anywhere clears it everywhere.
- **Leader badge.** A snapshot's Leader signs chat messages with a
  "★ Leader" badge, and picks its colour in Profile.
- **Landscape Mixer Control.** The top bar folds into a sidebar on the
  camera side - menu, Chat, BANK and Fine - and each strip's EQ, dynamics
  and insert buttons move beside the fader so it keeps its full length.
- **Chat on Mixer Control**, in the menu and on the landscape sidebar.
- **Server Syncing** is a cleaner card, and stays up until the new info
  has arrived. Mixer Control stays put through a resync; an aux mixer
  goes back to the aux list.

## 1.16.0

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
- **iPad layout.** On iPad, banks are always shown in a box in
  the middle of the top bar, and landscape uses the full layout with the
  menu docked on the left.
- If you leave the app unused for over an hour, you'll be asked for your
  password again.

## 1.15.0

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
- **Custom Banks is gone from the menu.** Making, filling, renaming and
  reordering banks now all happen in the bank panel's edit mode. Removing
  a bank and resetting to the mixer's banks are no longer available on
  the phone.

## 1.14.0

Needs desktop 1.25.0 or later; with an older desktop the menu has no
profile header.

- **Your profile.** The top of the side menu now shows your profile
  picture in a circle (a person figure until you add one) and your name,
  or your username if no first or last name is set. Tap it to open your
  profile, where you can change your photo, first name, last name,
  username and password. Changing the username or password asks for
  your current password. Your presets and chat messages follow you to a
  new username, and a new password signs your account out on your other
  devices.
- **Pictures in the chat.** Each message shows its sender's profile
  picture beside the bubble: everyone else's on the left, yours on the
  right, and a headset for the sound engineer. A new photo shows up in
  the chat on every phone straight away.

## 1.13.0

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

## 1.12.0

Needs desktop 1.23.0 or later; with an older desktop, usernames are shown
and Load lists only the current aux's presets, as before.

- **Names instead of usernames.** Accounts can now have a first and last
  name, set on the desktop. Where one is set, the share list and the
  "Owner:" and "Shared with" lines under presets show it instead of the
  username.
- **Presets from every aux.** Load lists every preset you can see, the
  current aux's first, and each row says which aux it was made for.
  Loading one made for a different aux asks before it goes ahead.

## 1.11.0

- **Dynamics 2 shows its mode.** Opened from a strip's GATE button, the
  Dynamics screen now shows Dynamics 2 alone, headed GATE, DUCKER or
  COMPRESSOR, whichever the console is running, and switches over when the
  mode is changed on the console.
- **Mode controls.** Gate and ducker: threshold, range, attack, hold and
  release. Compressor: threshold, ratio, attack, release and gain.
- **Curves follow the mode.** The graph and the strip's GATE button draw
  a ducker pulling the level down above its threshold, and a compressor
  bending it over.

## 1.10.0

- **Presets are private.** A preset you save is yours alone until you
  share it. The Load list shows "Owner: name" under presets other
  accounts have shared with you or made public.
- **Presets belong to their aux.** A preset loads back only onto the aux
  it was saved from. Save and Load both say which aux, and Load lists only
  that aux's presets. Presets saved before this load onto any aux.
- **Share presets.** Tap the ••• on one of your own presets to make it
  public, share it with particular accounts, or delete it.
- **Dark mode, always.** CLMix is now dark at all times, whatever the
  phone is set to. The light theme is gone, along with the sun/moon
  button on the login screen and the Dark mode switch in the menu.
- **Permissions badge always shows.** The gear on the login screen now
  carries a green tick whenever local network access is allowed, or a red
  mark when it is not, without having to tap it first.

## 1.9.0

- **Dynamics 1 shows its mode.** The heading reads COMPRESSOR, MULTIBAND
  or DE-ESSER, whichever the console is running.
- **Multiband controls.** LOW, MID and HIGH tabs, each with threshold,
  ratio, attack, release, gain and its own power button, and ALL for the
  overall threshold and gain and the two crossovers.
- **De-esser controls.** Threshold, ratio, attack, release, frequency and
  width. Frequency and width show the console's raw steps for now.
- **Power icon.** The section's IN button is now a power button.

## 1.8.1

- **Dynamics 1 has no gate.** Opened from a strip's COMP button, the
  Dynamics screen now shows Dynamics 1 alone, with no COMP/GATE switch
  and no gate on the graph. Opened from GATE it is unchanged.

## 1.8.0

- **Server Syncing.** When the CLMix server refreshes its information
  from the mixer, the app goes back to the AUX Only / Mixer Control
  choice (or to the aux list) and shows "Server Syncing" with a spinner
  until it is done. The aux list refreshes afterwards, so renamed auxes
  show their new names.

## 1.7.0

- **Permissions check.** A gear button beside the light/dark toggle on
  the login screen checks that CLMix can reach your local network. A
  green tick on it means everything is allowed; the first tap asks for
  access if it has never been asked for, and if it was turned down a tap
  opens CLMix's page in Settings, where the Local Network switch is.

## 1.6.0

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

## 1.5.0

- **Only the live input can be adjusted.** On a channel's input sheet,
  the input that is not selected - Main or ALT - has its 48V, Gain and Trim
  greyed out and locked. Its button stays usable, since it is how to
  switch over.
- **Main is locked when nothing is patched to it**, the same way ALT
  already was.
- **Gain and Trim can be typed in.** Tap the number box beside a dial,
  type the value and press Done. It is clamped to the dial's range and
  reads back formatted - typing 0 shows 0.0.
- **Gain dials turn more slowly**, a quarter of their old speed, so a
  head amp can be set without overshooting.
- **ALT can be selected on an input sitting at 0 dB.** It stayed locked
  on such an input, and locked again after switching back to Main.

## 1.4.0

- **Custom Banks.** Group the desk's channels your own way. Banks start
  from the console's own and can be edited from the phone, or reset back
  to the desk's.
- **Light and dark themes.** A sun/moon button on the login screen sets
  the theme for the whole app, the login screen included.
- **A reworked login screen.** New wallpaper, a refresh button and scan
  spinner for discovered servers, and manual entry only when none are
  found.
- **Full-screen mixer.** The status bar hides and the home indicator
  fades away, giving the faders the whole screen.
- **Better landscape.** The controls move to the camera side and the
  strips use the full height of the screen.
- **Smoother scrolling.** A sideways swipe across the channels scrolls
  them instead of moving a fader.
- **Back from the aux mixer** to the AUX Only / Mixer Control choice,
  for accounts that have both.

## 1.3.0

- **Personalization.** Accounts with permission can rename channels on
  their own aux screens. The names are theirs alone and never change
  the console.
- **Landscape support** on every screen.
- **A faster interface**, and faders that are easier to grab.

## 1.2.0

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
- **The ranges come from the desktop app.** They arrive when the app logs
  in rather than being built in, so a correction to them ships with the
  desktop rather than waiting on a release here.

## 1.1.0

The console itself, for the accounts trusted with it: its own channel
faders rather than one performer's sends, the input stage behind each
channel, and a mute that reaches everywhere at once. Plus narrower
strips, so more of the desk fits on a phone.

### Full Mixer Control

- **A choice after login.** An account granted Full Mixer Control is
  asked which it wants — *AUX Only*, the mix-one-send screen that has
  always been there, or *Mixer Control*, the console's own faders. The
  two choices are deliberately the same size and weight: neither is a
  default, and picking the wrong one reaches either someone's wedge or
  the whole room. Every other account goes straight to the aux list as
  before and never sees this screen.
- **The console's faders, pans and mutes.** The same strips, riding the
  channel itself instead of a send. The bank panel and the Fine drag come
  along; the aux picker and presets do not, because both belong to
  riding one send.
- **The channel's number above its name**, the way the desk refers to a
  strip. It is also the way in to that channel's input stage.

### The input stage

- **Gain and trim on dials**, opened from the number or name at the top
  of a strip. Deliberately dials rather than sliders: a head amp is set
  in small deliberate steps, and a phone screen is far too short to put
  60 dB of range on. Hold a dial and lean sideways — a little to the
  right creeps, further spins — and it stops the moment the finger
  lifts, so a pocket or a stray brush cannot move a head amp.
- **One span for both**, rather than a range each, so gain and trim read
  alike and neither dial is short of a value its parameter really holds.
- **48V and polarity.** 48V wears the warning red rather than the app's
  accent: it is the one control on the sheet that can damage a source, so
  it should look like a live state rather than a selected option.
  Polarity cannot damage anything, only sound wrong, so it takes the
  accent.
- **Rename a channel** by holding its name. Every surface in the building
  sees the new name, which is why it is a hold rather than a tap.
- **Nothing is shown that has not been reported.** A channel the console
  has not answered for yet reads a dash and its dials grey out, rather
  than showing 0 dB as though that were the setting.

### Hard mute

- **A mute that leaves the monitors too.** Off on every fresh entry to
  the screen, because it reaches every wedge in the building.
- **A strip muted under it breathes** rather than sitting still — it has
  to register in peripheral vision across a row of strips without
  becoming the thing the eye keeps snapping back to during a show.

### Channel strips

- **Narrower strips**, so more of the console fits on screen at once —
  five full strips where three and a half fitted before. Most of that
  came out of dead space rather than out of the controls.
- **The Mute button reads MUTE in both states.** It names the button
  rather than reporting the state; colour carries that, which reads
  faster across a row of strips, and the label no longer changes width
  as it toggles.
- **The dB scale reads as a scale.** Labels below unity carry their sign
  (-5, -10 … -60, -∞) — the ruler used to run 10, 5, 0, 5, 10 downward,
  the same "5" appearing twice with nothing to say which was which. The
  numbers are right-aligned so they all end against their tick line, and
  the lines now run all the way to the fader they point at.
- **The meter sits against its fader** instead of across a gap of dead
  space.
- **Long channel names stack onto a second line** instead of running out
  of room. Both lines are reserved on every strip whether the name needs
  them or not, so one strip's fader is never shorter than its
  neighbours' along the row.

### Demo mode

Demo sessions carry Full Mixer Control too, so the choice after login,
the console strips and the input stage behind them are all reachable
without a server — including a hard mute that really does drop every
simulated send.

### Compatibility

Full Mixer Control needs a desktop app that offers it, and an account it
has been granted to. Against an older desktop the new screen is simply
never offered, and everything else here works as it always did.
