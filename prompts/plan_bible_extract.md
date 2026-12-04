Convert the story bible draft below into the requested JSON structure.
Copy names, facts, and ordering exactly as written. Do not invent new characters, places, or objects.
Put the PROTAGONIST summary (who "you" are, defining limitation/weakness, and main goal) into `protagonist`, and the PROTAGONIST APPEARANCE visual description into `protagonist_appearance`.
For each place, put its physical passage to the next place into `connection` (empty string for the deepest place), not just the next place's name.
For each character, put ONLY their short 1-2 word name in `name`, their short role in `role`, their concrete visual description in `appearance`, what they know in `knows`, and what they want in `wants`.
For each object, set `found_in` to the exact place name from `places` where it is located.
Keep `bad_endings` in the exact shallow-to-deep order from the draft. Leave the reader/protagonist out of `characters` even if the draft gave them a name.

DRAFT:
{{draft}}
