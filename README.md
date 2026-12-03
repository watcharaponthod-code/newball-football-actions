# Newball football news

English football news Shorts with licensed football B-roll and original match graphics and a synthetic British sports-commentary voice. Maton verifies the Newball channel before publication. GitHub Actions checks every 30 minutes and may upload up to 15 Shorts each Bangkok day. It prioritizes approved current stories in football/queue.json and prepares additional match previews and full-time updates from the ESPN match centre. Each story has an availability date, expiry date, cited source, and approved narration. Publish mode requires NEWBALL_AUTO=true. The workflow skips out-of-date news and runs only on standard hosted runners.

The discovery workflow collects recent links from leagues, clubs, and football news feeds for review. It does not publish source headlines or add unreviewed stories to the broadcast queue.

Each beat selects two distinct clips from football/footage.json. The renderer downloads those clips through the footage MCP, labels the shots as illustrative, and credits each source.

Publishing requires match-specific highlights approved for editing and YouTube redistribution.
Add each cleared MP4 to the footage catalogue with kind=match_highlight, the exact match_key,
its public source and rights URLs, and the SHA-256 of the downloaded file. Match keys default to
the story ID. Each edit needs two distinct approved footage entries per beat. When coverage is
unavailable the scheduled job succeeds after checking readiness and skips upload.
