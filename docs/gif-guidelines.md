# Crisol GIF guidelines

## Palette

| Name | Hex | Meaning |
|---|---|---|
| Black | `#000000` | Background. Pure black, no tint |
| White | `#FFFFFF` | Answers, results, outputs, idle GPU, window titles that need focus |
| Orange | `#FF7A1A` | Thinking, activity, inputs, fixes |
| Red | `#E83420` | The user's request; failures (always with a cross) |
| Green | `#4CC46A` | Pass, loaded, saved. Nothing else |
| Yellow | `#FFD038` | Warnings (always with a triangle) |
| Grey, light | `#B4B4B4` | Secondary text and bars |
| Grey, mid | `#878787` | Labels, guide lines, wires |
| Grey, dim | `#3C3C3C` | Window frames, inactive parts |

- Status is shown by shape first, colour second: check, triangle, cross.
- Exception: code in the editor uses syntax colours (orange keywords, yellow
  functions, green strings, grey comments).

## Format

- 1000x360 px, loops forever.
- Under 1 MB, at most 48 colours, no dithering.
- 70 ms per frame (`connect` uses 100 ms to keep the scrolling code small).
- Font: DejaVu Sans Mono.

## Content

- One GIF per command, placed under that command's README heading.
- Figures tell the story. Add text only where a figure can't: command names,
  product names, short labels, and code or chat that must read as real.
- Show behaviour, not a list of features. Leave details to the Markdown.
- Show only what is implemented.
- Label invented data as illustrative.
- UI must be recognisable: a WebUI has its sidebar and model selector, an IDE has
  its file tree, tabs, line numbers and status bar.
- Request, thinking and answer keep the same colours in every chat view.
  Thinking is thinner and indented behind a guide line.
- The GPU is used where it helps the story. `connect` and `tune` don't need it.

## Motion

- Cause comes before effect: a status mark appears after its text, and values
  settle before they are saved.
- Make connections visible: what is selected is what loads, and data travels on a
  drawn path in the colour of the text it becomes.
- One thing to watch at a time.
- Slow down on new ideas, speed up repetition. Current loops are 10 to 15.5 s.
- Fade out at the end so the loop restarts cleanly. No flashing.
- A pointer needs a black outline so it stays visible over white.

## Workflow

1. Write what the viewer should understand, in one sentence.
2. Agree on a still frame (layout, colours) before animating.
3. Animate, then check size, colour count and loop length.
4. Watch it at README width before publishing. Still frames don't show pacing.

## Rebuild

Run `source/build.sh`. Output goes to `source/out/`. Each GIF has its own script;
`lib.py` holds the shared palette and shapes (`chat.py` is standalone, so a
palette change must be made in both).
