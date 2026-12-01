"""Reels bot: picks videos from the camera roll, edits them into Reels, and posts them to Instagram.

How it fits together:
  insights.py  reads your past posts and their stats, scores them, and asks Claude what works (data/reels/profile.json)
  library.py   finds videos in the Photos library and exports the chosen ones (Photos downloads them from iCloud)
  director.py  Claude: shortlists videos from thumbnails, then picks one and plans the edit (clip, hook, caption)
  editor.py    ffmpeg + Whisper: trims to 9:16, fixes HDR and loudness, burns in a hook and word captions
  graph.py     the official Instagram API (read posts and insights, publish Reels, refresh the token)
  store.py     the queue (data/reels/queue.json) and settings (data/reels/settings.json)
  bot.py       make_reel(), publish(), and tick(): the scheduler the Crimson server runs every few minutes

Run by hand:  .venv/bin/python -m crimson.reels status | sync | make | show | approve [--now] | reject | auto on|off
"""
