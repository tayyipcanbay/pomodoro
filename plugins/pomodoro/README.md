# Pomodoro

A study desk for university students, run together with Claude. You plan and review your studies in chat; you focus on the website's timer. Everything you and Claude write lands in one place, so the next conversation already knows where you are.

**Live site:** [pomodoro.tayyipcanbay.dev](https://pomodoro.tayyipcanbay.dev) · invite-only for now. **Source:** the website, the connector and this plugin are open source in one repository; you can also [run your own server](https://github.com/tayyipcanbay/pomodoro/blob/main/docs/self-hosting.md).

## Install

1. In Claude, open **Customize → Plugins → Add marketplace**, enter `tayyipcanbay/pomodoro`, then install **Pomodoro**. In Claude Code: `/plugin install pomodoro@tayyipcanbay` after adding the marketplace.
2. Open the plugin's **Connectors** tab and choose **Connect**.
3. Sign in with the Google account you use on the site, and allow access.
4. In any chat, say: *"Use Pomodoro: show my overview."*

You need a Pomodoro account first — it's invite-only. Ask for one, or request access from the site. Running your own server? Point the plugin at it with `make plugin-url URL=https://your.server` (see [self-hosting](https://github.com/tayyipcanbay/pomodoro/blob/main/docs/self-hosting.md#claude-plugin)).

## The skills

These switch on by themselves when they fit. You never name a skill; you just ask.

| Skill | What it does | Try saying |
|---|---|---|
| **study-setup** | Builds your account from a transcript, module handbook or timetable, and moves notes in from Notion or PDFs | *"Set up my semester: I study … and take … this term."* |
| **study-coach** | Picks what to study next, writes lecture notes with graphs and diagrams, tutors exercises hint by hint, runs mock exams, tracks mastery | *"What should I study now?"* · *"Quiz me on Runge–Kutta."* |
| **focus-sessions** | Plans sessions onto the timer with concrete goals, then checks in and logs them | *"Plan my study day: 3 hours, exam topics first."* |
| **weekly-review** | Reviews your week — time studied, mastery, deadlines — and plans the next one honestly | *"How's my semester going? Review it and plan next week."* |
| **research-companion** | Runs a thesis or research project: milestones, a paper library, experiments, supervisor-meeting briefs | *"Set up my research project with milestones to the deadline."* |
| **career-setup** | Builds your career profile from an old CV, a LinkedIn export or just talking it through, and agrees what you're aiming for | *"Here's my old CV — build my career profile from it."* |

## What Claude can touch

Through the connector, Claude reads and changes **only your own** data: your profile, courses, topics (with spaced-repetition mastery), notes, deadlines, projects, milestones, papers, experiments, focus sessions, log, and your career profile and tracks. It can't see anyone else's, and it never marks your goals done for you — you do that on the timer.

For career work you also decide what Claude starts from: under **Career → Sharing** you pick which categories of study data (courses and grades, topics, notes, projects and papers, the work log) the career tools hand over. Everything is off until you turn it on. That scopes what the career assistant works from by default; it isn't a wall — one connection has one key to your account, so asking Claude about a grade directly still works. The page says as much.

## Data and privacy

- The plugin runs no code on your computer. It holds the connector's address and six instruction files (the skills).
- When Claude uses a Pomodoro tool, it sends that tool's inputs — a note's text, a session's goals — to the Pomodoro server, which stores them in your account. Nothing goes anywhere else.
- Sign-in uses OAuth 2.1 with PKCE. The server stores only hashes of access tokens; access tokens last one hour.
- On the site, **Settings → Connected apps** lets you see and revoke Claude's access, download all your data, or delete your account.

## Checks

Every change to the skills is checked in CI: the skills follow the [Agent Skills](https://agentskills.io/) format, every connector tool a skill mentions exists with the arguments it uses (`tests/skills`), and NVIDIA [SkillSpector](https://github.com/NVIDIA/SkillSpector) scans the skills and the connector's tool descriptions for prompt injection, tool poisoning and the like (`scripts/check_skills.py`).

## License

MIT — see [LICENSE](LICENSE).
