# Impact Clip Finder

Finds every time a YouTube race broadcast's commentators mention Impact SimSport or one of our drivers, and saves those moments as MP4 clips you can post or edit.

## Download

| Your computer | Download |
|---|---|
| **Windows** 10 or 11 | [Impact-Clip-Finder-Windows.zip](https://github.com/CorbinLenaway/impact-clip-finder/releases/latest/download/Impact-Clip-Finder-Windows.zip) |
| **Mac with Apple chip** (M1, M2, M3, M4…) | [Impact-Clip-Finder-Mac-Apple-Silicon.zip](https://github.com/CorbinLenaway/impact-clip-finder/releases/latest/download/Impact-Clip-Finder-Mac-Apple-Silicon.zip) |
| **Mac with Intel chip** | [Impact-Clip-Finder-Mac-Intel.zip](https://github.com/CorbinLenaway/impact-clip-finder/releases/latest/download/Impact-Clip-Finder-Mac-Intel.zip) |

Not sure which Mac you have? Apple menu → **About This Mac**. It says **Chip: Apple M…** or **Processor: Intel**.

If the Apple-chip download isn't available, use the Intel one: it works on every Mac. On an Apple-chip Mac, macOS will offer to install Rosetta the first time you open it. Click **Install**.

## First launch

The app isn't signed with a paid Apple/Microsoft certificate, so your computer will warn you the first time. This only happens once.

### Windows
1. Right-click the downloaded zip → **Extract All** → **Extract**.
2. Open the extracted **Impact Clip Finder** folder and double-click **Impact Clip Finder.exe**.
3. If you see **"Windows protected your PC"**, click **More info** → **Run anyway**.

Keep the whole folder together. You can make a shortcut to the .exe for your desktop or taskbar.

If the app shows an error instead of opening, delete the extracted folder, right-click the zip → **Properties** → tick **Unblock** → **OK**, and extract it again.

### Mac
1. Double-click the downloaded zip to unzip it, then drag **Impact Clip Finder** into your **Applications** folder.
2. Open it. macOS will say it can't verify the app. Click **Done**.
3. Open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Impact Clip Finder. Confirm with **Open Anyway**.

After that it opens normally. If macOS ever says the app is **damaged**, paste this into Terminal once and open it again:
```
xattr -dr com.apple.quarantine "/Applications/Impact Clip Finder.app"
```

## Using it

1. Paste a broadcast link, add keywords (team name, driver names), and click **Find mentions**.
2. Every mention appears on the timeline and in the clip list. Click a clip to play it.
3. Fine-tune a clip's start and end (shortcuts: **I** / **O** set in/out at the playhead, **↑ ↓** move between clips, **X** include or skip).
4. Click **Download clips**.

Clips are saved to **Videos → Impact Clips** on Windows or **Movies → Impact Clips** on Mac, unless you choose another folder at the bottom of the window.

**Tips**
- YouTube's auto-captions mishear names. When you spot how a name was misheard, add that spelling as another keyword, or lower **Match strictness**.
- The app keeps its YouTube downloader up to date by itself. If downloads start failing, close and reopen the app.
- A clip of a long broadcast can take a minute or two to download.
- Only repost clips from broadcasters who are OK with it, and credit them.

**Something wrong?** Send the log file to the team manager:
- Windows: `%APPDATA%\Impact Clip Finder\clip-finder.log`
- Mac: `~/Library/Application Support/Impact Clip Finder/clip-finder.log`

---

## For maintainers

- `app.py` is the engine (caption search, clip downloads, local web server). `static/index.html` is the interface. `desktop.py` opens it in an app window. `updater.py` keeps yt-dlp current in the packaged app.
- **Run from source on a Mac:** `bash install.command` once, then `bash start.command`.
- **Release a new version:** change the number in `VERSION` and push to `main`. GitHub Actions builds the Windows, Mac Intel and Mac Apple Silicon apps, self-tests each one, and publishes them as a new Release. The download links above always point to the latest release.
