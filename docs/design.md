# Splice design: stained glass

This is the chosen design for the whole dashboard. The working example is
[design/stained-glass.html](design/stained-glass.html). Its data is simulated.

**The idea.** The file is a round church window at night. Every piece of the file is one pane.
Every network pours its own colour of hot glass. When the file is verified, the sun rises behind
the window and shows a picture that only this file has.

**Where the drama is.** Only the Downloads screen has the window and its light. All other screens have
the same stone wall, with candlelight from below and a little faint coloured light. They stay calm.

There is no light theme. The night belongs to the idea.

## Colours
Base colours, as CSS variables:

| Name | Value | Use |
| --- | --- | --- |
| `--night` | `#0b0807` | Behind the wall, and the darkest shade |
| `--raised` | `#1d1612` | Fields and the selected row on calm screens |
| `--button` | `#32271f`, hover `#57432f` | Buttons |
| `--text` | `#f3ecda` | Main text, and the selected button (with text `#17100c`) |
| `--soft` | `#cfc4b1` | Explanations and less important text |
| `--line` | `#f3ecda2e` | Lines between rows |
| `--edge` | `#857663` | Borders of fields |
| `--lead` | `#5d4c3c` | Lead and stone around coloured marks |
| `--warn` | `#ffb52e`, text on it `#221605` | Warnings, errors and keyboard focus |

Main text has a contrast of at least 9 to 1, and all other text at least 7 to 1. This counts for the brightest
place of the painted wall behind it. Old data is a little weaker, but never below 4.5 to 1.

Each network has a colour **and a number**, so nobody has to tell colours apart:

| Number | Main | Deep | Light | Pale | Number colour |
| --- | --- | --- | --- | --- | --- |
| 1 blue | `#2460cf` | `#12357f` | `#62a0ec` | `#bcd9f6` | white |
| 2 red | `#c91d33` | `#7c0f24` | `#ee6156` | `#f7b8a6` | white |
| 3 amber | `#f0a417` | `#b3640d` | `#fad25c` | `#fbeab2` | `#221605` |
| 4 green | `#189663` | `#0b5641` | `#5bca98` | `#c4edd2` | `#221605` |
| 5 violet | `#8d45a0` | `#522467` | `#bd87cf` | `#e4ccea` | white |
| 6 turquoise | `#2fc3d0` | `#0d6273` | `#7fe3e8` | `#cdf3f4` | `#221605` |
| unknown: grey | `#85807a` | `#4b4743` | `#b5afa7` | `#e2ded8` | no number |

- The server gives each network its number and colour when it joins a download, in the order of joining.
  Both stay the same until the download ends: also while it is unplugged, and after a refresh, a pause
  or a restart of the server.
- In later downloads a network gets the colour that it had last. So number 1 is not always blue. If that colour is
  taken in the new download, only the network that joins later changes. If both join at once, Splice keeps
  the colour of the one that it has known longer.
- From the seventh network on, the colours start again with a pattern in the glass, the stream and the mark:
  first stripes, then dots, then a net. From the 25th on, only the number tells them apart.
- Grey is only for panes of a network that nobody knows. It has no number.
- Red never means "error", because it is the colour of a network. Errors are `--warn` with words.

## Fonts
Both are bundled as woff2 files with their licences in `design/fonts/`, so they work offline.

| Font | Use | Weights |
| --- | --- | --- |
| Big Shoulders | Name of the app, titles, file names, large numbers, network numbers | 600 to 900 |
| Overpass | Everything else | 500, 600, 700 |

- Basic size on the Downloads screen: `1.35vh + 0.54vw`, and 14 px on a narrow window. It can be read from the back of a room.
- Basic size on calm screens: 17 px, and 16 px on a narrow window.
- Steps: 1, 1.15, 1.4, 2 and 2.3 times the basic size. Only the percentage and the result are larger.
- Numbers use `font-variant-numeric: tabular-nums`, so they do not jump.
- Sentence case everywhere. No text in capitals only.

## Spacing and shape
- Steps: 4, 8, 12, 20, 32 and 52 px.
- Downloads: the text is 2.8% from the left and at most 33% wide. The window fills the height.
- Below 820 px the text is above and the window below.
- Rows are separated by a 1 px line, not put into cards. Buttons have a 3 px corner. No shadows on calm screens.
- A button is at least 40 px high, or 44 px on a narrow window.

## Text rules
1. Texts stand one below another in normal page flow. None has a fixed position, so they cannot overlap.
2. The order is: Splice, file name, result, explanation, shares.
3. A file name has at most two lines. A longer one loses its middle and keeps its ending:
   `blender-5.0.0...x64.tar.xz`. The full name shows on hover and on keyboard focus.
4. If the space is short, the title becomes smaller first, then all texts.
5. Simple words, and every result also in words. The picture never is the only message.

## The connection
The status stands at the top right of every screen, as an icon and a word. Below 450 px wide the names of the
screens need this room. Then only a problem is seen there, as an icon, and the notice in the page says it in words.

| Word | When | The page says |
| --- | --- | --- |
| Connecting | The page was just opened | "Connecting to Splice…", after 0.4 s |
| Live | Connected | Nothing |
| Reconnecting | The connection broke | "Connection lost". After 4 s also how to start Splice |
| Stopped | The server said goodbye | "Splice was stopped", and how to start it |
| Logged out | The login ended | How to run `splice login`. Nothing of the downloads stays on the page |

- Old data stays, but at 85% strength and with its time. An old speed is never shown.
- The navigation shows only screens that are finished.
- **The menu** is right of the status: one button with three lines, called "Menu". It has "Log out", and later also
  Settings. Log out asks nothing, ends only the login of this browser, stops no download, and leads to the page
  for "Logged out". If Splice does not answer, the menu says so, and the browser stays logged in.
- Keyboard: Enter, Space or the down arrow opens it, the arrows move, Enter chooses, Escape and Tab close it.
- While the notice stands beside the window, the old percentage and amount are one line below it, and buttons that
  cannot work are hidden.

## The Downloads screen

### Nothing is downloading
- The church is seen from a few steps back, at night. The window is empty, the moon stands behind it, and its
  light lies on the floor. Candles burn on both sides.
- The words: "All is quiet", and the button "Check a link", which leads to the link checker. Below are the files that are paused, failed or just
  finished, and then the networks.
- Its 84 panes stand for no file. They have no numbers and no network colours.
- On a narrow window the picture is above the text and scrolls away with it.
- It is painted once for each size of the page. Nothing moves.

### Panes
- Pieces lie in rings, in file order, from the middle outwards and clockwise. Any number of pieces fits.
- Waiting: dark glass with stars. Fetching: a pool of hot glass with the number of its network.
- The glass in the pool rises with the bytes that really arrived (`fetching` in [api.md](api.md)). If two
  networks race for a piece, both streams reach it, and the level follows the one that is ahead.
- A pane is never shown as full before its piece is safe on the disk. Until then the level stops at 95%.
- With more than 400 pieces, one pane stands for several. The page says for how many. Its level is their finished and partial bytes together.
- The glass only shows once its stream has reached the pane. So it can be a moment late, but never too early.
- A piece that came back: a dashed edge in the colour of the network that left it.
- Checked: a thin golden edge.

### Networks beside the window
- Every network that joined this download, sorted by number. A row never disappears before the download ends,
  even if a phone was unplugged before its first piece. It then says "Unplugged", its mark is dark, and its
  channel cools down and stays empty.
- Up to two unplugged networks are named in the sentence below the amount. For more it gives their number.
- Old records have only an interface name, such as `wlan0`, and nobody knows which network that was. Their
  pieces are one line, "Earlier, network unknown", with an empty grey mark. It has no number, no stream and
  no speed, and cannot be watched. If such a network is connected and joins now, it gets its own row.
- Two networks that Splice cannot tell apart, such as two hotspots with the same name, share one row.

### Streams
- Every network has its own channel around the window, 3.7% of the window's radius wide. Channels never touch.
- All glass runs clockwise, then straight towards the middle. The channels are ordered so that no
  stream crosses the entrance of another one on its first way round.
- Where a stream must go over another channel, its dark edge shows which one is on top.
- A stream starts at the numbered mark in the row of its network. Its width shows the speed.
- **Watching a network:** click or tap its row, or one of its panes. With the keyboard: Tab, then Enter. Its stream
  and its panes get a light edge, and everything else steps back. The same click again, a click beside the
  window, or Escape ends it. Only moving the mouse never changes anything.
- Tested with 1, 2, 3 and 5 networks. With more than 7, the channels must become narrower:
  `min(0.037, 0.26 / number)`. Tested with 9. On a narrow window their names are then very short.

### Endings
| Ending | Picture | Words |
| --- | --- | --- |
| SHA-256 or SHA-512 matches | Full colours, sunlight through the church, and the seal | "SHA-256 matches", then "Verified." |
| MD5 or SHA-1 matches | The same colours and sunlight. No seal | "Matches the MD5 checksum", then what it cannot show. Never "Verified" |
| No checksum given | The same pattern, frosted and pale, with grey light. No seal | "Complete. No checksum was given, so it could not be compared with the original." |
| Wrong checksum | **None.** The glass cracks and a third of it falls out | "Wrong checksum. Do not open it.", on `--warn` |

- The SHA-256 of the file chooses the pattern, and the networks and their shares choose the colours.
  The same file with the same shares always gives the same picture.
- The page gets the SHA-256 only at the end. So it cannot show the picture too early.
- The shares are whole percents, as the page shows them, and the order of the networks does not matter. All of this
  is in the database, so the picture is also the same after a restart.
- **The seal** is a light round stamp with a tick, beside "Verified." It is stamped 3.9 s after the match. Nothing
  else on the page may look like it.
- After a wrong checksum the networks are not listed. The box says what to do next.
- The title names the algorithm. MD5 and SHA-1 only show that a file was not damaged by accident, because
  somebody can prepare two different files with the same code.

### Other states
These follow the same rules, but only `waiting_for_network` is in the example:

| State | Look | Words |
| --- | --- | --- |
| `queued` | Empty window, no streams | "Waiting for another download to finish." |
| `checking` | Empty window, no streams | "Checking the link on every network." |
| `verifying` | The panes that were read again get a light edge: gold when comparing, grey without a checksum | "Comparing with your SHA-256 checksum: 42%" or "Reading the file for its fingerprint: 42%", and a progress line |
| `paused` | Panes stay, streams are gone | "Paused. 92 of 378 MB are safe." |
| `paused`, but something must be decided | The same | `message` and `action` of the error. Resume asks first |
| Run by a terminal | Panes, but no streams | "A terminal runs this download, and shows its speed." The buttons are off |
| `waiting_for_network` | The same | "No network is connected. Connect one to go on." |
| `failed`, not a wrong checksum | Panes stay, no cracks | `message` and `action` of the error |
| Size unknown | One dark round pane: one stream into the middle, no level | The amount so far, no percentage |
| Size known, but no pieces | One round pane that fills | "This server sends the file in one go, so only one network can bring it." The others say "Not needed" |

With several downloads, one has the window. The others are calm rows below the list of networks,
with their name, percentage and a thin line. Files that run or wait stand first. A click puts one into the window. If nothing runs, "Back to
all files" leads to the quiet church.

The end of the watched file is always shown, even if others run. After the ending and 6 more seconds the window goes
to the next running download. A file that was opened by a click stays until the user leaves it. A file that ended
since the page was opened can be opened again from its row, and then its picture is there at once.

### Buttons of a file
- Pause, Resume or Retry, and Cancel always stand in the row of a file and below the file in the window. Cancel has
  no background, so it is quieter.
- After a click the button says "Pausing…" with a turning mark, and both buttons are off until the server has
  answered and the new state is there. They keep the focus of the keyboard.
- Cancel asks first. Retry and Resume ask only if something would be deleted, or if the unfinished file may be
  another one. The button that changes nothing comes first and has the focus. Escape means the same.
- If the server says no, its message and next step stand below the buttons.

## Motion
| What | Time |
| --- | --- |
| A stream reaches the window | 0.35 s |
| Glass runs into every corner of a pane | 0.85 s |
| Glow, then cooling: yellow, orange, ember, colour | 1.75 s, from the edge to the middle |
| A network is unplugged: its glass goes grey and fades | 0.9 s |
| Sunrise in the window | 2.3 s |
| Stepping back to see the church | 3.1 s, from 1.5 s after the match |
| The room wakes up: from the moonlit church to its window | 1.6 s. The glass runs after 1.3 s |
| Back to the quiet church | 3.1 s, 6 s after the ending. From a finished window only the light changes |
| Calm screens | 0.15 s, only for hover, opening and closing |

- The full sunlight is only for the ending. During the download only the hot panes give light.
- **Reduced motion:** nothing moves. Every state and the finished picture appear at once.
- An ending starts when it is first seen. It waits for a hidden tab.

## Quality levels
| Level | Sharpness, at most | Width, at most | Soft light around streams | Bright drops in the streams |
| --- | --- | --- | --- | --- |
| High | 2 | 2560 | Yes | Everywhere |
| Medium | 1.25 | 1920 | Yes | Everywhere |
| Low | 1 | 1366 | No | Only from the mark to the channel, and into the pane |

- **Auto** is the default. It starts at High, or at Low without a graphics chip. After two slow periods it goes one level down. During an ending nothing is repainted; the new level then counts from the next download.
- Without a graphics chip every level is limited to 30 frames a second, and pictures have the exact size of the page.
- No frame is drawn in a hidden tab or when nothing moves. The data has its own timer, so drawing never holds it up.

Rules that keep it cheap:
1. Everything that does not move is painted once. A pane is painted only when it changes.
2. While downloading there are two layers: the wall with the window, and the moving glass.
3. The ending mixes two finished pictures of the church. All soft light is painted at a quarter of the size, also
   the glow of panes that have just filled. All of it goes onto one small sheet, which is laid over the window once.
4. The pictures of the ending are painted in seven small steps, one in each frame.

Measured in Chromium on a Ryzen 7 6800H with three networks. "Slow laptop" is an imitation: 2 cores, and
page code slowed down 3 times. It is not a test on a real old computer.

| Situation | Download | Ending | Longest pause at the match | Processor, in % of one core |
| --- | --- | --- | --- | --- |
| Graphics chip, all levels, both sizes | 60 | 60 | 0.05 s | 13 to 29 |
| No chip, all levels, 1366x768 | 30 | 30 | 0.04 s | 27 to 36 |
| No chip, all levels, 1920x1080 | 30 | 30 | 0.06 s | 47 to 66 |
| Slow laptop, no chip, Low, 1366x768 | 30 | 30 | 0.09 s | 94 to 102 |
| Slow laptop, no chip, Low, 1920x1080 | 30 | 30, single frames up to 0.06 s | 0.16 s | 112 to 132 |

Firefox with a graphics chip, High, 1366x768: 60 in the download and 58 to 59 in the ending.

The ending of the page itself, in Firefox at 1920x1080 with three networks on the same invisible screen: 57 pictures
a second at High with the chip and 59 at Low, and 30 without a chip, which is the limit. Single frames took up to
0.1 s with the chip. Preparing the pictures took up to 0.2 s in one step without a chip, before anything moves.

The page itself, without endings, in Firefox at 1920x1080 with five networks on the same computer. The screen was
an invisible one, so no display was used:

| Situation | High | Medium | Low |
| --- | --- | --- | --- |
| Graphics chip, pictures a second | 54 | 51 | 57 |
| No chip, limited to 30 | 29 | 29 | 29 |

In the same test the prototype reached 42 to 45 with the chip at High. Download speed with the page open and
without a chip: 99 MB/s, and 101 MB/s with it closed. Without any network limit: 571 and 617 MB/s.

A small file has few, large panes. Each one that had just filled threw its own full-size light, and with about twelve
at once this was most of the work. Since the final review they share one small sheet. Measured with 300 MB at 38 MB/s
and three networks, in Firefox at 1920x1080 and High, on the same invisible screen:

| | Before | After |
| --- | --- | --- |
| Graphics chip, pictures a second | 46 to 52 | 58 to 60 |
| Own code for one picture | 19 to 21 ms | 13 to 14 ms |
| No chip, limited to 30: own code for one picture | 19 ms | 12 ms |

Before this version, the ending without a chip had 25 frames a second at 1920x1080 and used 86% of a core.

## Component rules
| Component | Rule |
| --- | --- |
| Page title | Big Shoulders 800, twice the basic size. One for each screen |
| Main button | `--text` with dark letters. At most one on a screen. It says what happens: "Check link", "Start download" |
| Other button | `--button` with light letters |
| Button that deletes | Like other buttons. It opens a question that names what is deleted: "Delete the unfinished file? 152 MB are lost." |
| Field | `--raised`, 1 px border in `--edge`, label above it. An error stands below it in `--warn`, with words |
| Row | A line above it, name on the left, main number on the right. The whole row can be clicked if it opens something |
| Network mark | Round, number inside, 3 px edge in `--lead`. Only for the networks of one download |
| Status | Always a word. An icon from lucide-react may stand beside it. Alone only on a phone, if the page says the same in words |
| Progress line | 4 px, `--text` on `--line`. No glass and no colour change |
| Message | Plain text in the page. Errors get a `--warn` line on the left and say what to do next |
| Empty screen | One sentence and the one thing that helps. Downloads shows the empty window |
| Focus | 3 px in `--warn`, on everything that can be reached with the keyboard |

## The other screens
They are made for reading and working. They have the same two fonts and the same rows, on the stone wall:
dark bricks, warm light from the two lower corners, and the soft light of a coloured window at the top right.
These colours mean nothing. There is no window, and nothing in the background moves. Only the link checker stands in
the church instead.

**Navigation.** Five words in one line at the top: Downloads, Link checker, Networks, History, Settings. The
current one has a 3 px line in `--text` below it. On a narrow window the line can be scrolled. The current
name is always in view.

**Link checker.** On the left are a box for the link, a smaller one for an optional checksum, and the button
"Check link". The boxes have round corners of 12 px, like the panes, and no handle. They grow with their text, so a long link or
checksum is always seen whole. The answer stands directly
below the button. It is a title in words, such as "Ready for several networks", then the explanation, the next
step, the file and the button "Start download". Below them is one row for each network: a round mark in the
colour of its lantern, name, size, and the outcome in words. The scene is on the right, or above the form on a
narrow window. It is described [below](#the-scene-of-the-link-checker).
- While it checks, each row says "Waiting for an answer" until the real answer of this network comes. There is no
  percentage, because nobody knows one.
- The button "Start download" appears only if the link works. It is then the main button. The page goes to
  Downloads, and this file has the window.
- A mistake in a box stands below it: an empty or invalid link, several links, or a wrong checksum format.
- SHA-256, SHA-512, SHA-1 and MD5 are recognised by their length, so their name is not needed.
- A change of the link removes the old result. A look at Downloads does not. A logout clears everything.
- If a file ends while this page is open, its ending waits until Downloads is seen.

### The scene of the link checker
The same church, with a small round window of 12 panes of plain dark glass and faint moonlight. One lantern hangs
above it for each connected network, with its name. Its colour is the one that a new download would give it.

| What happened | Lantern | Glass |
| --- | --- | --- |
| No link yet | Off | Dark |
| A link is in the box | Glows softly | Dark |
| No answer yet | Bright, and a thin beam searches the glass slowly | Dark |
| This network can get the file | Its light passes, and lands on the floor | A spot in its colour |
| This network cannot | Dim, and the beam stops at the edge | Dark |
| Several networks, same file | The beams that can share it meet | One warm white light. Name and size stand in it on the floor |
| Only one network works | - | All of it in this one colour |
| Different files | The colours stay apart | A spot for each |
| A web page, refused, missing, no answer | All dim | Dark, with the outline of a page, an iron grille, a broken pane, or mist |

- The search only means "waiting". It has no end and no steps, and it stops when the real answer comes.
- The words never wait for the light. The light needs about a second and always goes on from what is seen.
- **Start download:** the small window grows in 1.6 s until it lies exactly on the big one, which then appears in
  its place. The words come after 0.9 s. Every other way between the screens has no movement.
- Reduced motion: every state is there at once, the beams stand still, and the big window replaces the small one.
- The picture has no content of its own: everything in it is also in words on the left.
- The quality levels and the limit of 30 without a graphics chip are the same as for the big window. When nothing
  moves, nothing is drawn.

Measured while three beams search, for 4 s each, in Firefox on the computer from above with an invisible screen:

| Situation | High | Medium | Low |
| --- | --- | --- | --- |
| Graphics chip, 1366x768 | 59 | 59 | 60 |
| Graphics chip, 1920x1080 | 60 | 60 | 60 |
| No chip, limited to 30, 1366x768 | 30 | - | 30 |
| No chip, limited to 30, 1920x1080 | 30 | - | 30 |

Single frames took up to 0.08 s.

**Networks.** One row for each network: an icon for its type, its name, the interface and the status in
words. On the right is the amount used today and the limit, as "52 MB of 2 GB", with a thin line if there is
a limit. It says clearly that limits are not enforced yet while `enforced` is `false`. Coloured marks are not
used here, because a colour belongs to a network only inside one download.

**History.** One row for each file: name, size, date and the result in words. On the left is the file's
window as a small still picture of 56 px, with these rules: full colour if verified, pale
if not, and no picture if cancelled. Beside the scene of the link checker, this is the only art outside Downloads. A click on it shows the window
in the church again. "Clear history" asks first and says that the files are kept.

**Settings.** One column of at most 640 px with fields and labels: folder, connections for each network,
downloads at the same time. Below them are the quality level (Auto, High, Medium, Low) and "Reduce motion",
which are saved in the browser. Each change says "Saved" beside the field.

## What the API must add
Points 1 to 7 are built. They are described in [api.md](api.md).

**Needed for this design**
1. **`sha256` of the finished file**, `null` until the download is `completed` and always `null` after a
   wrong checksum. The server must also calculate it if the user gave SHA-512, SHA-1, MD5 or nothing.
   Without a checksum, this costs one more read of the file.
2. **`verified_bytes` also for that reading**, when no checksum was given. The state can stay `verifying`.
   The words on the page must then say "Reading the file for its fingerprint", not "Comparing".
3. **`checksum_result`**: `matches`, `wrong` or `not_given`. A clear field is safer than putting it together
   from `state`, `checksum` and the error code, because "verified" depends on it.
4. **Keep `sha256` and `checksum_result` in the database**, so the history can show the same picture
   and result. Older downloads have `null`, and get no picture.

**Useful, but the design works without them**

5. `completed_at`, for the date in the history and the time that a download took.
6. Progress inside a piece, at most four times a second, so that the pool shows a real level.

7. The answer of each network of a link check when it comes. It is sent over the live connection.

**Left out for now**

8. The reason why a piece came back: unplugged, too slow, or an error. Today the page only knows that it did.

Nothing else is missing for the five screens.

## Honest limits
- Panes that come in quick succession with five fast networks are many at once. Watching one network helps.
- On a phone with five networks the numbers in the panes are small, about 9 px.
- Long network names are shortened with "..." on a narrow window. The full name shows on hover, but not on touch.
- Patterns from two different codes can be related, because there are seven families.
- The calm screens are described here, but not drawn yet.
