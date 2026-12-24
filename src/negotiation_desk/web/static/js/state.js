// Folds the events of a run into what the page shows. Live runs and recordings go through the same code.

export function initial() {
  return {
    phase: "idle", // idle, working, question, proposal, finished, stopped
    run: null,
    request: null,
    suppliers: [],
    round: 0,
    calls: 0,
    costUsd: 0,
    notesProblem: null,
    rejections: [],
    questions: [],
    proposal: null,
    finished: null,
    stopped: null,
  };
}

export const fold = (events) => events.reduce(reduce, initial());

export function reduce(state, event) {
  const handler = HANDLERS[event.type];
  return handler ? { ...state, ...handler(state, event) } : state;
}

const HANDLERS = {
  started: (_, { type, seq, at, ...run }) => ({ phase: "working", run }),
  resumed: () => ({ phase: "working", stopped: null }),
  answer: () => ({ phase: "working", questions: [] }),
  request: (_, { type, seq, at, suppliers, ...request }) => ({
    phase: "working",
    request,
    suppliers: suppliers.map(({ id, name }) => ({
      id, name, status: "active", terms: null, ok: false, prices: [], turns: [], notes: [], writing: null,
    })),
  }),
  notes: (state, { notes, problem }) => ({
    notesProblem: problem,
    suppliers: state.suppliers.map((s) => ({ ...s, notes: notes[s.id] ?? [] })),
  }),
  round: (_, { round }) => ({ round }),
  usage: (_, event) => ({ calls: event.calls, costUsd: event.cost_usd }),
  offers: (state, { round, offers }) => ({
    suppliers: state.suppliers.map((supplier) => {
      const offer = offers.find((o) => o.supplier === supplier.id);
      if (!offer) return supplier;
      const earlier = supplier.prices.filter((p) => p.round !== round);
      const prices = offer.terms ? [...earlier, { round, price: offer.terms.unit_price }] : earlier;
      return { ...supplier, status: offer.status, terms: offer.terms, ok: offer.ok, prices, writing: null };
    }),
  }),

  writing: (state, event) => onSupplier(state, event, (s) => ({ ...s, writing: event.attempt })),
  turned_down: (state, event) =>
    onTurn(state, event, (turn) => turn.turnedDown.some((t) => t.draft === event.draft) ? {} : ({ // repeated after a crash
      turnedDown: [
        ...turn.turnedDown,
        { draft: event.draft, rules: event.rules, feedback: event.feedback, replaced: event.replaced },
      ],
    }), true),
  sent: (state, event) =>
    onTurn(state, event, () => ({
      ours: { kind: event.kind, message: event.message, terms: event.terms, sources: event.sources },
    })),
  closing: (state, event) =>
    onTurn(state, event, () => ({ closing: { kind: event.kind, message: event.message } })),
  reply: (state, event) =>
    onTurn(state, event, () => ({
      theirs: { withheld: null, original: null, message: event.message, terms: event.terms },
    })),
  withheld: (state, event) =>
    onTurn(state, event, () => ({
      theirs: { withheld: event.reason, original: event.original, message: null, terms: event.terms },
    })),
  missed: (state, event) => onTurn(state, event, () => ({ missed: true })),

  question: (_, { questions }) => ({ phase: "question", questions }),
  proposal: (_, { type, seq, at, ...proposal }) => ({ phase: "proposal", proposal }),
  decision: (state, { approved, reason }) => ({
    phase: "working",
    proposal: null,
    rejections: approved ? state.rejections : [...state.rejections, { round: state.round, reason }],
  }),
  finished: (state, { type, seq, at, ...finished }) => ({
    phase: "finished", finished, proposal: null, questions: [], stopped: null, suppliers: atRest(state),
  }),
  stopped: (state, { message, resumable }) => ({
    phase: "stopped", stopped: { message, resumable }, suppliers: atRest(state),
  }),
};

const atRest = (state) => state.suppliers.map((s) => ({ ...s, writing: null }));

function onSupplier(state, event, change) {
  return { suppliers: state.suppliers.map((s) => (s.id === event.supplier ? change(s) : s)) };
}

function onTurn(state, event, change, stillWriting = false) {
  return onSupplier(state, event, (supplier) => {
    const known = supplier.turns.find((t) => t.round === event.round);
    const turn = known ?? {
      round: event.round, turnedDown: [], ours: null, theirs: null, closing: null, missed: false,
    };
    const changed = { ...turn, ...change(turn) };
    const turns = known ? supplier.turns.map((t) => (t === known ? changed : t)) : [...supplier.turns, changed];
    return { ...supplier, turns, writing: stillWriting ? supplier.writing : null };
  });
}
