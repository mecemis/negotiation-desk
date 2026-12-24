# 7. The public page plays recorded runs

**Status:** accepted, 2026-12-24

## Context

Somebody who finds the project should see a negotiation within a minute, without installing anything. A run takes a few minutes, needs a model, and pauses for a person. Somebody who does install it should be able to negotiate on the same page.

## Decision

- **One stream of events.** The web layer reads LangGraph's `tasks` stream, subgraphs included, and turns it into about twenty kinds of events. The graph does not know about the page, so the measured code stays as it was measured.
- **A recording is the event file of a real run.** The public page and `desk web` use the same code to show it. Waiting times are shortened during playback, and the text is untouched.
- **Recordings are not picked.** The three plans, including what the buyer says, were committed before the runs. Each was recorded once, and only a technical failure would have allowed a second try. A recording that was interrupted goes on from where it stopped, without marks of the break. The page links to the measured averages.
- **The live page is for one computer.** The server listens on 127.0.0.1, accepts only its own Host and Origin, and works on one negotiation at a time. Text from models and suppliers only ever becomes a text node, and the content policy allows no inline script.
- **No build step.** Plain HTML, CSS and JavaScript modules, served by FastAPI or by GitHub Pages.

## Alternatives

- **A public live demo** would let visitors type their own request. It also needs a server, a paid key, and protection against abuse.
- **React with a bundler** pays off for a larger interface. This is one page.
- **Streamlit or Gradio** are quick to build with, but cannot play a recording without a server.

## Consequences

- The public page costs nothing to run and cannot be abused.
- Visitors watch and approve, but cannot change the request. The page shows them how to run it themselves.
- A new kind of step in the graph stays invisible on the page until the web layer translates it.
