# Using ZeroDive

To install it, see the [README](../README.md#quick-start).

A small bar opens at the top of the screen with the microphone on. Drag it anywhere; a stop button and the X appear when the mouse is on it. Stop ends the task, the talking and any question, and turns the microphone off: ZeroDive hears nothing until you click the microphone. The bar stays open; the X closes ZeroDive. Say what you want, for example:

- "Open calculator." "What is 47 times 12?" On Windows it opens an app as you would: it clicks Search on the taskbar, types the name and clicks the app.
- "Which button gives me the square root?" It circles the button by hand, with an arrow and a label, and does not press it. The drawing goes away when you click the button, press Esc, ask for something else, or after 2 minutes.
- "Draw a circle around the dog", "make it blue and thicker", "underline that title", "draw an arrow from this to that", "write hello on the screen", "clear the drawings". It can point at things that are only part of a picture.
- "Okay, press it for me." It remembers the whole chat, every request and step and the text it has read or seen on the screen (about 450,000 tokens; when that is full it compacts the oldest text to a summary by itself, and still looks up single lines of it on your PC), until you say "new chat" (or right-click the bar) or close it. In a long task it keeps its earliest steps in short form and goes on for up to 300 rounds while it gets somewhere.
- "Play this game with me", then "faster", "not there, further north". It keeps a goal until all of it is finished, and your next words go on with it. When you ask for something else, close its window or say stop, the goal is over and it does not go back to it by itself. It looks at the pictures, turns and zooms a map or globe with the mouse, and decides by itself instead of asking you.
- "Find all the pairs", "drag the ball through the maze", "click every red circle as soon as it shows up", "put these in order". It gives such things to a quick helper on your PC, which does not ask the AI at every step.
- "Start this song and play it, the keys are Z and X." It plays rhythm games where a ring closes in on every circle, such as osu!, and games where notes fall in columns, such as osu!mania. Tell it the keys. It learns the size and speed from the first note, so it may miss that one; when you retry the same song it still knows them, even if the song failed at once. "Retry and play" starts playing right after the click. Leave the mouse alone meanwhile; Esc stops it. Play offline and signed out: osu! bans bots.
- "Place the mouse on the taskbar", "on the minimize button of Notepad", "in the top right corner", "a bit to the left". It moves the mouse there and does not click. A taskbar that hides itself comes up.
- "Scroll to Refunds", "go to the bottom", "back to the top". It scrolls there in one go and stops when the words are in view, also in a list at the side of the window. For words that are only in a picture it scrolls step by step and looks.
- "Minimize this", "close Notepad", "close this tab". It clicks the window's own button with the mouse, and asks Windows directly only when that does not work.
- "Stop."
- "Close yourself", "quit ZeroDive". It closes itself at once, also in the middle of a task. At the end of a request ("close Notepad and then yourself") it finishes the rest first.

The speaker button turns its spoken answers off or on, and ZeroDive remembers that. You can also say "mute yourself" or "unmute yourself": it does so without a word, and a running task goes on. The speaker, mic, stop and close buttons also work while a task is running. So does right-clicking the bar for the settings: the task waits until you close them, and Esc then closes the settings without stopping it. The typing bar grows with a longer text. You can also click it and type while a task runs: the task pauses until you press Enter, press Esc or go to another window. Subtitles appear only when you ask something, or when a command fails or needs your OK. To turn them off, right-click the bar and untick "Subtitles when I ask something"; "Show the chat" in the same menu has everything that was said. `Ctrl+Alt+G` turns the microphone on and off. It also turns itself off after 3 quiet minutes; to change that, right-click the bar and choose "Turn the mic off when quiet": 3, 5, 10 or 30 minutes, or Never. You can type instead. One task without the window: `.venv\Scripts\python -m zerodive "open calculator"`. Choose a model with `-m openrouter:openai/gpt-6-luna`.

**With a screen reader (Narrator, NVDA or JAWS):** press `Ctrl+Alt+Shift+G`. That switches on "Screen reader support", which is off otherwise and is also in the settings. Then:

- `Ctrl+Alt+Shift+G` goes to the typing bar from any program. Up and Down read the chat, `Shift+F10` opens the settings, and Esc goes back to your program. A running task waits meanwhile.
- In the settings, the arrow keys or Tab go through the choices and read them out, Enter chooses, Esc goes back.
- Answers, problems and questions are told in words, a permission question with the whole command or message in it. You have 3 minutes to answer instead of 1.
- "Which button" and "where is it" are answered with the name of the button and its shortcut instead of a circle on the screen.
- The microphone is off until you press `Ctrl+Alt+G`, because it would also hear your screen reader. Headphones help while it is on.
- ZeroDive speaks its answers itself. With its voice turned off, your screen reader gets them, but it may read them only while the typing bar or the settings are in front.

For nothing to leave your PC, choose Ollama or LM Studio as the provider and leave the transcription on This PC. If ZeroDive says that the model has no room for the request, set the context length to 8192 or more in Ollama or LM Studio.

**When it asks for permission:** say yes or no, or what you want instead. "Don't reset, continue" refuses the reset, and the task goes on with your words. Only a clear yes is taken as a yes.

**To give permission once:** name what it may do, in the request or as the answer: "you have my permission to reset", "you can reset as many times as you want", "yes, and don't ask again". Or press "Allow, and don't ask again" on the card. "Don't ask again" counts for that kind of step, in that program, until you start a new chat or close ZeroDive; "you have my permission" without it counts for the task. "Don't ask again" without saying for what is about what you just allowed, and makes every other kind of step ask only once. A window with 20 tabs or more is still asked for when your request spares one ("close all except ..."). "Ask me first" takes it back. Paying, transferring money, formatting, and resetting a password, an account or a PC are asked every time. Only your own words count, never text on the screen.

**Changing the model**

Right-click the bar and choose a provider, model and thinking effort. If the provider needs a key, you can paste it there. ZeroDive saves it in `.env` on this PC. It checks that the new model answers before switching. The first time, it also uses six small pictures to check how accurately the model can point. Your choice takes priority over `ZERODIVE_MODEL` in `.env`. Where supported, ZeroDive uses the selected effort for corrections, multi-step requests and repeated failures. It keeps simple actions quick. Claude manages its own thinking effort when connected directly. Through OpenRouter you can choose it.

**Changing speech recognition**

Right-click the bar and choose a transcription provider and model. The choices include OpenRouter, Mistral, OpenAI, Groq and This PC. This PC is free, works in English and sometimes mishears names. ZeroDive tests a new provider with a second of near silence before switching. Only the selected service receives audio. Most providers return text when you finish speaking. Inworld’s live model and This PC show words while you speak.

**Speaking in real time**

**Typing while you speak:** click where the text should go and say "keep typing as I speak" (or "type what I say", "start dictation"), then go on talking. Your words appear at the cursor while you say them, and small mistakes are put right when a sentence is over. Everything you say is text until you say "stop typing", press Esc or click stop. With a transcription provider that is not live, each sentence appears when it is finished. A request such as "type a thank-you note to Anna" still goes to the model, once you have finished saying it.

ZeroDive starts each step when you go on to the next one or pause, so you can keep talking: "close Brave, and open ChatGPT, and scroll down". With subtitles on, you can see draft words as you speak. This needs a live model: Inworld’s, or This PC, a small English model (36 MB, downloaded once) that writes along about every third of a second and reads the whole sentence once more when you finish.

For any request, ZeroDive can start preparing a response once it recognizes a stable phrase. While idle, it can carry out one clear opening step locally. Try “Open Brave and search for Wikipedia”, “Scroll down and read the next paragraph” or “Move the mouse to the top right and tell me what’s there”. The rest of the request can follow without a pause. Speech recognition can make mistakes. Press Esc to stop.

Model-generated commands wait for the final transcript. If you change your wording, ZeroDive discards the draft plan and uses the full request. A spoken correction such as “go back” or “don’t click” can interrupt an active task early.

**To change its voice:** right-click the bar and choose Voice. There are eight natural ones, American and British, and the one built into your computer; a click lets you hear it. Heart is used unless you choose another. The natural voices are free and speak on this PC, so the words go nowhere. They are downloaded once (132 MB). Until that is done, the built-in voice speaks; it also steps in when a natural voice fails, when the computer is too slow for it, and for text that is not in Latin letters. Names that are not in its word list are sounded out, so some come out wrong.

**When an app asks whether to save:** say "close Blender, don't save it" and it presses Don't Save. Say only "close Blender" and it asks you first. This also works in apps that paint their own buttons.

- "Export the last 30 days as Excel." It checks the dates and the format, waits until the file is in your Downloads folder and tells you its name. "Find the invoice from March and open it" looks through the names of your files in Desktop, Documents, Downloads and Pictures.
- "Summarize this page", "list all the prices in text". Such answers are written in the card under the bar in full; only one short sentence is spoken. They are shown even when subtitles are off.

**Several things at once:** say more while it works, such as "also export the menus, as CSV" or "while that runs, write a note". It keeps a list of subtasks, which you see when you open the chat, and is not done before all of them are. It has one mouse, so it does them one after the other, but it uses the time in which one of them only needs waiting. A question in between is answered, and then the task goes on.

**When something takes its time** (an upload, an installation, a countdown before a button works), it works out how long that will take, shows it in the bar, looks again then and goes on. You can use other windows meanwhile. When it is over, ZeroDive waits until you let go, returns to its own window and looks at it afresh. It gives up and looks when nothing has moved for some minutes, and after half an hour.

**To copy a part of a text:** say "copy the session ID", "copy the second sentence" or "copy everything from Dear Ana to the signature". ZeroDive drags the mouse from the first letter to the last one, checks that exactly this is selected, copies it and checks what was copied. This also works across lines and for text longer than the window. A program that does not tell Windows where its letters are gets a triple click or a drag over the whole line instead. On a Mac it always works that second way.

**To act in the right moment:** say "click Join as soon as it opens" or "when the price drops below 40, open the order page". ZeroDive prepares what it can, watches the screen without asking the AI each time, and clicks the moment the words or the number appear. For something only visible in a picture or video, the AI has to look, which takes a second or two.

**To take something back:** say "undo that". It takes back every step of your last request: text it typed, boxes it ticked, windows it opened, closed, minimized or maximized. Say it again for the request before. Only things that are still as ZeroDive left them are changed. For other steps, such as a click on a button, the model uses the program's own undo. What was sent, paid or deleted for good cannot come back, and it tells you so. A closed program opens again, but what was not saved in it is gone.

**When something comes up by itself** (an error, a question, an offer), ZeroDive notices it before its next step, stops there, reads it and deals with it, or asks you. It watches on this computer; only when something came up is the model asked again, with what the new window says. Notifications in the corner of the screen do not interrupt it, and it does not watch while no task is running.

**Stopping or correcting a task**

Press Esc or say "stop" to cancel. While ZeroDive works, you can say "wrong", "back" or "slower". "Quit this level" ends the previous goal so it won’t try to resume playing. To change the method while keeping the goal, try "Find the hardest level. Don’t search. Use the list."

For guidance, ask "Where is Save?" To move the pointer without clicking, say "Just hover over Save". For exact typing, try `Type exactly "Hello  there!"`. ZeroDive checks these common English patterns before sending input. Recognition and screen labels can be imperfect. Use Esc if it misunderstands.

**On the side, without stopping:** "keep playing, and write on the screen how you do it", "keep going and show me a list of easy dinners" or a question that needs no look at the screen. The task goes on while ZeroDive writes or answers, after 1 to 2 seconds. This works in every task, not only in games. Anything that needs the mouse, the keyboard or a look at the screen still interrupts, because there is only one mouse. So does a complaint.

**When it gets nowhere:** ZeroDive notices when the same step keeps leading back to the same screen. It then tries another way, and if that does not help either it stops and says so. Steps you asked for many times ("click it 20 times") are not affected.

**When you take the mouse:** ZeroDive lets go at once and waits; the bar says "Paused, the mouse is yours". It goes on when the mouse has been still for 2 seconds, or 4 seconds after a click or a key of yours. If you clicked or typed, it looks at the screen again before it does anything. A tiny bump does not count. It cannot notice you during the few milliseconds of its own click, during a drag (under a second), or your keys while it is typing itself. (OpenAI [says](https://help.openai.com/articles/20001745) Skydive pauses too and may take the pointer again when you stop; it gives no time.)

**Close ZeroDive before playing Valorant** or any game with anti-cheat. ZeroDive refuses to start while it sees one running, but its list of games is short.

