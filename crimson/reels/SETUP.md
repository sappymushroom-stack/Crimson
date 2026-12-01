# Connecting the Reels bot to Instagram (one time, ~10 minutes)

The bot uses Instagram's official API, so the account stays in good standing. You need your
Creator/Business account and a free Meta developer app.

1. Go to https://developers.facebook.com, log in, and click **My Apps → Create App**.
   Pick the use case **"Manage messaging & content on Instagram"**. Name it anything (e.g. "Crimson").
2. In the app, open **Instagram → API setup with Instagram login**.
   Under **Generate access tokens**, click **Add account** and log in with your Instagram account.
   Allow everything it asks for. The bot needs: `instagram_business_basic`,
   `instagram_business_content_publish`, `instagram_business_manage_insights`.
3. Click **Generate token** next to your account and copy it.
4. Open `~/Crimson/.env` in a text editor and add one line (don't paste the token into chat):
   ```
   IG_ACCESS_TOKEN=paste-the-token-here
   ```
5. Restart Crimson (`crimson restart`), then check it worked:
   ```
   crimson reels sync
   crimson reels status
   ```

The token lasts 60 days and the bot renews it on its own every 20 days (saved in data/reels/token.json).
If it ever stops working, generate a new token (step 3) and replace the line in .env.

Using Facebook Login instead (a Page-linked token from Graph API Explorer)? Also add
`IG_API_HOST=graph.facebook.com` and `IG_USER_ID=<your Instagram business account id>`; those tokens
aren't renewed automatically.

## Day to day
- "Crimson, show me the reel": opens the waiting reel in QuickTime and reads the caption.
- "Post it now" / "approve it" (posts at the next best hour) / "scrap it" (makes another).
- "Crimson, turn on auto posting": it stops asking. "Turn off auto posting" to go back.
- "Pause the reels bot" / "resume the reels bot".
- Terminal: `crimson reels status | make | show | approve [--now] | reject | auto on|off | pause | resume | per-day N`
- Log: `logs/reels.log`. Finished videos: `~/Library/Application Support/Crimson/reels/out/`.

The first time the server exports a video, macOS asks to let it control **Photos**. Click OK.
