# Interactive CRM demo

From the repository root with Docker Compose v2 and Python 3 installed, run

```sh
python portfolio/showcase/start.py
```

Open [the dashboard](http://127.0.0.1:18101/ui/) and sign in as **manager@example.test**. Copy DEMO_PASSWORD from the automatically generated local file in this folder named .env.showcase. Keep that file private and retain it for subsequent starts. The database is seeded once and persists between sessions.

1. Open **Emails waiting for approval**. Edit a synthetic draft and review the changes. Delivery and calendar sync are disconnected. Avoid approving drafts in this demo.
2. Open **Leads**, find Grace Kim and inspect her appointment form. Review scheduled meetings on **Appointments**.
3. Compare the team pipeline in **Deals** with the home totals. For optional SQL analytics sign in as **admin@example.test** with the same demo password. The assistant requires a running local Ollama instance with qwen3:8b or set DEMO_MODEL to an installed model.

Use synthetic records only. All demo users share one generated password. The API is bound to loopback. Never expose this stack to the internet. To stop without removing the demo database run `python portfolio/showcase/start.py stop`.
