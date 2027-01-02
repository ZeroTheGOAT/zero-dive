# Learning a game by playing it

## Just say "play this game"

Open a game in a window and say "Play this game". Windows only for now.

1. The first time, ZeroDive watches one round and tries the keys and the mouse. That round is lost on purpose.
2. The AI model writes a small program for the game. This takes a few minutes. The program looks at every picture on your PC and acts at once, because the model itself needs 1 to 2 seconds for a look.
3. It plays up to 3 rounds, looks at what went wrong after each one, and changes the program. It stops when it has won.
4. The best program is saved in the folder `skills`. The next time, it plays at once, one round, without asking the AI model how to play.

When a round is running already, it does not watch first. It asks for a short first program at once, plays with that, and puts better ones in its place while the round goes on, at most six programs in a round. It can still be too late for a game that is over within seconds. Say which keys the game uses: that saves it time.

Learning uses your API credit: up to about 12 longer questions for a new game. "Practise this game 5 rounds" makes it go on learning, up to 8 rounds at a time.

What you say counts: "Play this game, you have to shoot the balloons" helps it. Press Esc to stop.

The program can only look at the game, do sums, press letters, digits, arrows, Space and Enter, and use the mouse inside the game. It has no way to reach files, other programs or the internet. Pictures of the game go to your AI model while it learns.

It does not win every game. Sites may record or publish what is played on them, so prefer an offline or signed-out mode.

The rest of this page is about the older way, which is started from a terminal.

ZeroDive can work out a game by itself, write a skill for it, and get better round by round. This is separate from the voice bar for now: it is started from a terminal.

```powershell
.venv\Scripts\python.exe -m zerodive.learn "dino game" --window Chrome --rounds 10
```

- `--window` is a part of the title of the game's window. Without it, click the game within 5 seconds.
- `--rounds` is how many rounds it practises, 1 to 50.
- `--play` plays one round with what it knows, without the AI model.
- `--list` shows what it has learned.

Press Esc to stop. The best version so far is kept.

## What it does

1. It looks at the game once and works out the rules, the goal and where the score is.
2. The AI model writes a skill. The PC then plays with it by itself, many times a second.
3. After each round it reads the score and looks at the last moments, to see where points were lost.
4. It changes one thing and plays up to three rounds with it. The change stays only when it scored better by more than luck. Otherwise it goes back.
5. The best skill is saved in the folder `skills` on this PC. The next practice starts from there.

## What a skill can do

A skill is a list of rules made of fixed blocks: find things by colour, size, place and movement, then tap or hold a key, click, point or steer. It is not a program. It cannot open anything, use Esc, Alt, Ctrl or the Windows key, or act outside the window of the game. For aim trainers it chooses between the ways to aim that ZeroDive already has.

## Limits

- Single-player and offline games only. It refuses when the AI model sees other players or a ranked mode, or when a game with anti-cheat is running. Do not rely on that alone.
- It needs a score on the screen after each round, and a way to start again.
- It finds things by colour. Games where everything looks alike, or that need planning, such as Tetris or chess, are beyond these blocks.
- Every change needs the AI model, so practice costs a little. Screenshots of the game go to that model and are not saved.
