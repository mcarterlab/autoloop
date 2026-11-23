# state — kid

The CHILD loop. It has its own queue, state, history and gate, so it survives a
restart and hands its result up cleanly. It only runs when its parent names it.
