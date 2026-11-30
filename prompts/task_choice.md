End on a moment demanding a decision and provide exactly {{n}} distinct choices (`is_ending: false`).

Choice rules:
- Short imperative actions (2-8 words), never already performed on this page.
- Different kinds of action (e.g. act vs observe, advance vs avoid, speak vs stay silent). Never offer "go back" or "do nothing".
- Use ONLY items, people, and places already present on this page or in established facts.
- Set `leads_to_ending: true` only for a reckless/fatal choice (never spoil the consequence in the label); at least one choice must keep the story going (`leads_to_ending: false`).
