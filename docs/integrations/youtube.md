# YouTube publishing

<!-- Offline contract only; verified against the YouTube Data API v3 resumable-upload guide 2026-10-07. -->

zeocore carries the parts of publishing a finished video that need no custody: the
provider client, the byte transfer and the job directory. The channel's token never
reaches the machine that has the file, and multi-GB files never pass through the
service that holds the token. The executor that advanced a job, and its pairing with
ZEOconnect, were removed (see the release notes): whoever runs a publish brings
their own runner and their own route to the token.

| Piece | Module | Runs where | Holds |
|---|---|---|---|
| Provider client | `zeo_core.integrations.google.youtube.service` | wherever the channel's token is held | the channel's OAuth token, injected |
| Byte transfer | `zeo_core.integrations.google.youtube.transfer` | the device with the file | one upload session link |
| Job directory | `zeo_core.integrations.google.youtube.job` | the device | the record of one publish |

Install with `uv pip install -e ".[youtube]"`.

## How one upload works

1. The caller asks the provider client for an upload session, sending the size, the
   sha256, the title, the privacy and any `publish_at`; the client opens a resumable
   session with the token and returns only the session link.
2. The device sends the bytes to that link in 16 MiB chunks (`ResumableTransfer`).
   - **Every attempt starts by asking YouTube how many bytes it has**
     (`Content-Range: bytes */SIZE`). A dropped connection, a killed process or a reboot
     therefore continues at the exact byte.
   - Connection errors, timeouts, 429 and 5xx answers back off (up to 60 s) and try again
     for as long as the session lives.
   - The video exists only once the last byte lands, so no resend can create a second one.
3. The thumbnail, captions and playlist follow. Captions and playlists are checked
   first, so nothing is added twice.

With `publish_at`, the video is uploaded early as private and YouTube itself makes it
public at that time. A large upload therefore has hours or days to recover from problems.

## A lost answer never becomes a duplicate

- A job records `final_chunk_sent` before sending the request that carries the last byte.
- If that answer is lost and the session has expired, the provider client's
  `find_upload` looks for the upload by title and file size. File size is visible only to
  the channel owner.
  - **One match** is the upload.
  - **Several matches** are ambiguous and need a person.
  - **No match** means a new session.
- Without `final_chunk_sent`, a lost session is always safe to replace: an unfinished
  session creates nothing.

## The job directory

`job.json` and `authorization.json` are written once. After that the directory only
grows: events are appended to `events/%010d.json`, and `receipt.json` is written once,
at the end. State is the fold of the events. The one exception is `youtube.json`, which
holds YouTube's data and is replaced or deleted (see the 30-day rule below).

The identifiers use ZEO Runtime's occurrence derivation, so Runtime can adopt the same
files (`job.runtime_identity`; the tests carry vectors computed by Go).

## YouTube data is kept for at most 30 days

The YouTube API Services Developer Policies (§III.E.4) limit stored authorized data to
30 calendar days, unless it is refreshed:

- **Only `youtube.json` holds YouTube data:** the video's id, privacy, schedule and
  link, plus when they were fetched. The write-once files (`job.json`, the events,
  `receipt.json`) never contain anything YouTube returned.
- **A record is refreshed or deleted.** A record older than the limit must be refreshed
  with one read, or deleted, and a `provider_data_dropped` event says when and why.
- **What stays:** the job's own record, meaning what was sent, the authorization, and
  that a publish happened.

## Test track

Use a dedicated test channel and upload as `private`. The tests in
`tests/test_integrations/google/youtube/` run against a fake upload server that keeps real
byte offsets: dropped connections, lost answers, expired sessions and refused links. No
live request has been made by this package.
