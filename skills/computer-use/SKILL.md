---
name: computer-use
description: Use when the job needs the real desktop: click, type, open apps, read the screen. Real actions, verify each one.
version: 1.0.0
author: Orchestra
categoria: base
origine: base
---

# Computer Use

Some jobs live outside files and browsers: desktop apps,
system dialogs, installers. Tools: `computer_screenshot`
(capture), `screenshot_view` (show the capture to the model),
`computer_click` (click, double click), `computer_drag` (drag),
`computer_clipboard` (copy, paste), `computer_clipboard_read` (read
text), `computer_clipboard_write` (write text),
`computer_window_posizione` (move or resize a window),
`computer_window_screenshot` (one window only),
`computer_screenshot_region` (one screen region),
`computer_wait` (wait for a window or screen change), `computer_type` (type),
`computer_open` (open an app). Real side effects every time.

## How

1. `computer_screenshot` first, always: never click from
   memory of a previous screen. UI state goes stale fast.
2. `screenshot_view` with the path the capture returned: the
   capture alone is a file, and a file is not a screen. Without
   it you describe a screen you have never seen.
3. One action, one verification: after click, double click, drag,
   copy, paste or type, take another screenshot, `screenshot_view`
   it, and confirm the expected state before the next step.
4. Prefer `computer_open` with the app name over navigating
   menus by coordinates: names survive UI restyling, pixels
   do not.
5. Type into the focused field only: click the field first,
   then `computer_type`, then verify the text landed.

## Rules

- Destructive actions (delete, overwrite, send, install)
  get explicit user confirmation first, describing exactly
  what will happen. No confirmation, no click.
- If the screen does not change after an action, stop and
  re-screenshot instead of clicking harder: repeated clicks
  on the wrong spot cause the damage.
- Credentials are never typed from chat and never stored:
  if a login is needed and no saved login exists, stop and
  ask the user.
