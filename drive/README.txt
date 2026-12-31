Cratekeeper on this drive

Use it on a computer that does not have your Rekordbox library. A sync there reads
Tidal, downloads missing music to this drive, and copies playlists and albums to the
music player. It never changes Rekordbox. The next sync on your own computer brings the
new music into Rekordbox.

Mac
  Double-click "Cratekeeper (Mac).command". If the Mac asks whether Terminal may use
  files on this drive, allow it.

Linux
  Open a terminal and run (put in the place where the drive is mounted):
    bash "/media/YOU/Storage/Cratekeeper/cratekeeper-linux.sh"

To sync without the web page, add the word sync at the end.

First start on each computer
  - It needs internet and takes a few minutes.
  - ffmpeg must be installed. If it is missing, you see the command that installs it.
  - The first copy to the player reads every playlist file once, to find what changed.
    Later copies are faster.
  - Everything goes into the folder .cache/cratekeeper-drive in your home folder. Delete
    that folder to remove Cratekeeper from the computer.

Rules
  - Use the drive with one computer at a time. Quit Cratekeeper (Ctrl+C in its terminal
    window), then eject the drive.
  - Your Tidal login is on this drive. Whoever has the drive can use your Tidal account.
    If you lose it, change your Tidal password, and ask Tidal's support if that also
    ends the login on the drive: Tidal does not say so.
  - Do not delete the folders "home", "app" and "h2-music-sync".
