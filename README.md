# Newball football news

English football news Shorts with original graphics and a synthetic British sports-commentary voice. Maton verifies the Newball channel before publication. GitHub Actions checks every hour for current, unpublished stories in football/queue.json. Each story has an availability date, expiry date, cited source, and approved narration. Publish mode requires NEWBALL_AUTO=true. The workflow skips out-of-date news and runs only on standard hosted runners.

The discovery workflow collects recent official match, league, club, and tournament links for review. It does not publish source headlines or add unreviewed stories to the broadcast queue.
