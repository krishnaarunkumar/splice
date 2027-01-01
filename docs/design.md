# Splice design: stained glass

This is the chosen design for the whole dashboard. The working example is
[design/stained-glass.html](design/stained-glass.html). Its data is simulated.

**The idea.** The file is a round church window at night. Every piece of the file is one pane.
Every network pours its own colour of hot glass. When the file is verified, the sun rises behind
the window and shows a picture that only this file has.

**Where the drama is.** Only the Downloads screen has the church, the glass and the light. All
other screens use the same colours, fonts and lines on a plain dark page.

There is no light theme. The night belongs to the idea.

## Colours
Base colours, as CSS variables:

| Name | Value | Use |
| --- | --- | --- |
| `--night` | `#0b0807` | Page |
| `--raised` | `#1d1612` | Fields and the selected row on calm screens |
| `--button` | `#32271f`, hover `#57432f` | Buttons |
| `--text` | `#f3ecda` | Main text, and the selected button (with text `#17100c`) |
| `--soft` | `#cfc4b1` | Explanations and less important text |
| `--line` | `#f3ecda2e` | Lines between rows |
| `--edge` | `#857663` | Borders of fields |
| `--lead` | `#5d4c3c` | Lead and stone around coloured marks |
| `--warn` | `#ffb52e`, text on it `#221605` | Warnings, errors and keyboard focus |

All normal text has a contrast of at least 10 to 1 on its background.

Each network has a colour **and a number**, so nobody has to tell colours apart:

| Number | Main | Deep | Light | Pale | Number colour |
| --- | --- | --- | --- | --- | --- |
| 1 blue | `#2460cf` | `#12357f` | `#62a0ec` | `#bcd9f6` | white |
| 2 red | `#c91d33` | `#7c0f24` | `#ee6156` | `#f7b8a6` | white |
| 3 amber | `#f0a417` | `#b3640d` | `#fad25c` | `#fbeab2` | `#221605` |
| 4 green | `#189663` | `#0b5641` | `#5bca98` | `#c4edd2` | `#221605` |
| 5 violet | `#8d45a0` | `#522467` | `#bd87cf` | `#e4ccea` | white |
| 6 slate | `#6f8a93` | `#3c5059` | `#a5bcc2` | `#d9e4e4` | `#221605` |

- The numbers follow the networks of one download, sorted by `id`. The picture then looks the same
  again in the history.
- From the seventh network on, the colours start again. The number keeps them apart.
- A pane that nobody recorded (network 0) is slate and has no number.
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

## The Downloads screen

### Panes
- Pieces lie in rings, in file order, from the middle outwards and clockwise. Any number of pieces fits.
- Waiting: dark glass with stars. Fetching: a pool of hot glass with the number of its network.
- The glass in the pool rises with the bytes that really arrived (`fetching` in [api.md](api.md)). If two
  networks race for a piece, both streams reach it, and the level follows the one that is ahead.
- A pane is never shown as full before its piece is safe on the disk. Until then the level stops at 95%.
- With very many pieces, one pane stands for several. Its level is their finished and partial bytes together.
- A piece that came back: a dashed edge in the colour of the network that left it.
- Checked: a thin golden edge.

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
  `min(0.037, 0.26 / number)`. **This is not tested yet.**

### Endings
| Ending | Picture | Words |
| --- | --- | --- |
| Checksum matches | Full colours, sunlight through the church | "SHA-256 matches", then "Verified." |
| No checksum given | The same pattern, frosted and pale, with grey light | "Complete. Not verified, because no checksum was given." |
| Wrong checksum | **None.** The glass cracks and a third of it falls out | "Wrong checksum. Do not open it.", on `--warn` |

- The SHA-256 of the file chooses the pattern, and the networks and their shares choose the colours.
  The same file with the same shares always gives the same picture.
- The page gets the SHA-256 only at the end. So it cannot show the picture too early.
- If another algorithm was used, the title names it, such as "SHA-512 matches".

### Other states
These follow the same rules, but only `waiting_for_network` is in the example:

| State | Look | Words |
| --- | --- | --- |
| `queued` | Empty window, no streams | "Waiting for another download to finish." |
| `checking` | Empty window, no streams | "Checking the link on every network." |
| `paused` | Panes stay, streams are gone | "Paused. The finished panes are safe." |
| `waiting_for_network` | The same | "No network is connected. Connect one to go on." |
| `failed`, not a wrong checksum | Panes stay, no cracks | `message` and `action` of the error |
| Size unknown | No panes: one stream into the middle | The amount so far, no percentage |

With several downloads, one has the window. The others are calm rows below the list of networks,
with their name, percentage and a thin line. A click puts one into the window.

## Motion
| What | Time |
| --- | --- |
| A stream reaches the window | 0.35 s |
| Glass runs into every corner of a pane | 0.85 s |
| Glow, then cooling: yellow, orange, ember, colour | 1.75 s, from the edge to the middle |
| A network is unplugged: its glass goes grey and fades | 0.9 s |
| Sunrise in the window | 2.3 s |
| Stepping back to see the church | 3.1 s, from 1.5 s after the match |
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
3. The ending mixes two finished pictures of the church. The soft light is painted at a quarter of the size.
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
| Status | Always a word. An icon from lucide-react may stand beside it, but never alone |
| Progress line | 4 px, `--text` on `--line`. No glass and no colour change |
| Message | Plain text in the page. Errors get a `--warn` line on the left and say what to do next |
| Empty screen | One sentence and the one button that helps: "No downloads yet." and "Check a link" |
| Focus | 3 px in `--warn`, on everything that can be reached with the keyboard |

## The other screens
They are made for reading and working. They have the page colour `--night`, the same two fonts and the same
rows. They have no church, no window, no grain, no glow and no moving background.

**Navigation.** Five words in one line at the top: Downloads, Link checker, Networks, History, Settings. The
current one has a 3 px line in `--text` below it. On a narrow window the line can be scrolled.

**Link checker.** One wide field and the button "Check link". The answer is a title in words, such as "Ready
for several networks", then the explanation and the next step. Below it is one row for each network: name,
outcome in words, size. The button "Start download" appears only if the link works. While it checks, the
page says so. It shows no percentage, because the API does not give one.

**Networks.** One row for each network: an icon for its type, its name, the interface and the status in
words. On the right is the amount used today and the limit, as "52 MB of 2 GB", with a thin line if there is
a limit. It says clearly that limits are not enforced yet while `enforced` is `false`. Coloured marks are not
used here, because a colour belongs to a network only inside one download.

**History.** One row for each file: name, size, date and the result in words. On the left is the file's
window as a small still picture of 56 px, with these rules: full colour if verified, pale
if not, and no picture if cancelled. This is the only art outside Downloads. A click on it shows the window
in the church again. "Clear history" asks first and says that the files are kept.

**Settings.** One column of at most 640 px with fields and labels: folder, connections for each network,
downloads at the same time. Below them are the quality level (Auto, High, Medium, Low) and "Reduce motion",
which are saved in the browser. Each change says "Saved" beside the field.

## What the API must add
Parts 1 to 6 are built. They are described in [api.md](api.md).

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

**Left out for now**

7. The reason why a piece came back: unplugged, too slow, or an error. Today the page only knows that it did.
8. Progress of a link check for each network. `POST /api/link-check` answers only when all are ready.

Nothing else is missing for the five screens.

## Honest limits
- Panes that come in quick succession with five fast networks are many at once. Watching one network helps.
- On a phone with five networks the numbers in the panes are small, about 9 px.
- Long network names are shortened with "..." on a narrow window. The full name shows on hover, but not on touch.
- Patterns from two different codes can be related, because there are seven families.
- The calm screens are described here, but not drawn yet.
