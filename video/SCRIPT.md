<div align="center">

# Video Scripts

### DelayDesk &nbsp;·&nbsp; `P2-DELAYDESK`

</div>

Voice: OpenAI gpt-4o-mini-tts, voice cedar, speed 1.08. Images: generated for these videos. Captions are burned in and match this script word for word.

## Video 1: Walkthrough

About 3 minutes (3:12). File: `P2-DELAYDESK_walkthrough_web.mp4`.

### Scene 1: Fog in Vienna

> One foggy morning in Vienna, and thousands of passengers want their money back! This is Corvia Airways, the case-study airline. Fog, a French air traffic control strike, a cabin crew walkout, and a run of technical faults. Under EU law, every disrupted passenger can claim 250, 400 or 600 euros.

### Scene 2: Four systems

> Each claim takes a person 25 minutes, because the truth is spread across four systems. Was the flight three hours late at the door, or did it only land late? Was the weather code true, or did the operations log say broken starter valve? Did the passenger even board?

### Scene 3: One condition

> Leadership wants an agent. Legal and Finance agree, on one condition. No money moves without an officer when the rules say so. A pending approval must survive a restart. And nobody is ever paid twice.

### Scene 4: Welcome

> Welcome to Project 2. DelayDesk! An agent that settles flight delay claims, and knows exactly when to stop and ask a human.

### Scene 5: A person in the loop

> In sprint one, your agent learned from tests. This one works with a person. A Claims Officer who reviews it, corrects it, and teaches it.

### Scene 6: The DelayDesk loop

> Here is the loop. Tools gather the facts, and every number comes from code. The agent decides by the Claims Handbook. Then the officer gate checks rules A1 to A4. If an officer is needed, the run pauses with interrupt, and is saved in SQLite. Hours later, the officer approves, edits or rejects. Command resume picks it up. The agent pays once, with an idempotency key. And the officer's notes are remembered for later claims.

### Scene 7: The traps

> But the data argues with itself, on purpose. The door opened at two hours fifty seven. Not three hours. Tenerife is inside the EU, so it is 400 euros, not 600. The station coded weather, but the METAR says CAVOK. Clear skies. One Delhi flight was operated by a partner airline. A fog cancellation owes no compensation, but it still owes care. And an old handbook is still in the folder.

### Scene 8: What is in the repo

> The repo gives you everything. 60 claims in 10 languages. 46,500 flights with door times and delay codes. Bookings, payments, weather and air traffic feeds. The Claims Handbook, and the real EU261 law. Plus a starter, an officer bot, and a scorer.

### Scene 9: How you are scored

> Here is how you are scored. Believe every passenger: 39. Perfect decisions, never ask the officer: 75. Perfect decisions, ask about everything: 85. Your target is 80 or more, with a small model. And mentors run your agent on 30 hidden claims.

### Scene 10: Watch first

> Watch Agent Builder on Skool first. Class 17, Human in the Loop, and Class 22, Prebuilt Middlewares, are the core. Then Classes 2, 9 and 20 for tools and the agent loop. Class 10 for the checkpointer. Classes 12 and 13 for long-term memory.

### Scene 11: What you submit

> You submit your code, one clean run of all 60 claims with its score, an architecture note and a report, proof that a paused claim survives a restart, and a five minute demo.

### Scene 12: Due date

> The sprint runs from Tuesday, 15 December, to Sunday, 27 December. That Sunday is the deadline. Build the agent that knows when to ask. Welcome to DelayDesk. Let's build.

## Video 2: Human in the loop, the DelayDesk way

About 1 minute (1:15). File: `P2-DELAYDESK_hitl_web.mp4`.

### Scene 1: Sounds easy

> Human in the loop sounds easy. Pause, ask, continue. But DelayDesk makes you get three hard ideas right.

### Scene 2: Idea 1: the officer gate

> One. The officer gate decides when to pause. Gate too little, and money moves that should not. Gate everything, and the officers drown. So DelayDesk pauses on four rules. A1: the payout is 600 euros or more. A2: you refuse or reduce because of extraordinary circumstances. A3: a claims company filed it. A4: the claimant mentions a lawyer or a regulator. Anything else goes straight through.

### Scene 3: Idea 2: interrupt and the checkpointer

> Two. A plain input call dies with the process. Interrupt is different. It freezes the run into the checkpointer. Now the process can die, and nothing is lost. Hours later, a new process opens the same thread, and Command resume carries the officer's answer in.

### Scene 4: Idea 3: the node reruns, so pay with a key

> Three. On resume, the paused node runs again from its first line. So a payment made before the pause fires twice... unless it carries an idempotency key, built from the claim, the passenger and the payment type. Same key, same payment. Paid once.

### Scene 5: Where it is taught

> Class 17 and Class 22 teach exactly this. Now go build it.
