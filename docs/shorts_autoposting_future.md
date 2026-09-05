# Auto-Posting Shorts to Social Platforms (Future Work)

## Overview

Currently, the YouTube Automation System generates platform-ready vertical Shorts with captions and metadata, but does not automatically publish them to Instagram Reels or TikTok.

## Why Auto-Posting is Out of Scope Today

### Instagram Reels (Graph API)
- Requires a **Business or Creator account** linked to a Facebook Page
- Requires OAuth2 credentials and explicit business approval from Meta
- API quotas and rate limiting apply per-account
- Thumbnail/preview generation and media validation add complexity

### TikTok (Content Posting API)
- Requires formal approval from TikTok (business application process)
- API access is granted only to approved enterprise partners
- Regional restrictions and compliance rules vary by jurisdiction
- Testing and staging environments have limited feature parity

## Current Workflow

1. **Generate**: Pipeline produces clips with signal analysis + moments
2. **Package**: Shorts are written to `storage/shorts/{video_id}/{platform}/` with captions
3. **Manual Review**: Operator inspects manifests and captions in storage
4. **Manual Post**: Operator logs into each platform and uploads clips

Files are stored at: `storage/shorts/{video_id}/{platform}/clip_*.caption.txt` + manifest

## Future Implementation Notes

When auto-posting becomes feasible:
- Extend `ShortsPackager` with `publish(manifest, platform_credentials)` method
- Handle OAuth flows per platform
- Validate response status and generate publish audit logs
- Implement retry logic and partial failure handling
- Add compliance checks (content flagging, region locks, etc.)

