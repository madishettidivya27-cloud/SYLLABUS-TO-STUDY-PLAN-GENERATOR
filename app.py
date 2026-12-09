import json
import os
import urllib.request
from datetime import date, datetime, time, timedelta

import pandas as pd # type: ignore
import streamlit as st # type: ignore


st.set_page_config(
    page_title="Smart Study Planner",
    page_icon="📚",
    layout="wide",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600;700;800&family=Kalam:wght@400;700&display=swap');

    .stApp {
        background: #f7f5ff;
        color: #21194b;
        font-family: 'DM Sans', sans-serif;
    }

    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #302262, #492d8d);
    }

    [data-testid="stSidebar"] * {
        color: white;
    }

    .hero {
        background: linear-gradient(110deg, #ded2ff, #f0e9ff 55%, #dce8ff);
        border-radius: 22px;
        padding: 25px 30px;
        margin: 8px 0 20px;
    }

    .card {
        background: white;
        border: 1px solid #e7e1f5;
        border-radius: 17px;
        padding: 18px;
        margin-bottom: 14px;
        box-shadow: 0 4px 15px #3820780b;
    }

    .tip {
        background: linear-gradient(110deg, #fff1ca, #fff7e5);
        border-radius: 17px;
        padding: 18px;
        font-family: 'Kalam', cursive;
        font-size: 20px;
    }

    .stButton button[kind="primary"] {
        background: #512bb7;
        color: white;
        border: 0;
        border-radius: 11px;
        font-weight: 700;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


if "topics" not in st.session_state:
    st.session_state.topics = []

if "plan" not in st.session_state:
    st.session_state.plan = []

if "done" not in st.session_state:
    st.session_state.done = set()


def parse_topics(text):
    """Parse one topic per line: Topic | Difficulty | Hours."""
    topics = []

    for line in text.splitlines():
        parts = [part.strip() for part in line.split("|")]
        name = parts[0].strip("-• ") if parts else ""

        if not name or name.lower() in {"topic", "topics"}:
            continue

        difficulty = parts[1].title() if len(parts) > 1 and parts[1] else "Medium"
        if difficulty not in {"Easy", "Medium", "Hard"}:
            difficulty = "Medium"

        default_hours = {"Easy": 1.0, "Medium": 1.5, "Hard": 2.0}[difficulty]

        try:
            hours = float(parts[2]) if len(parts) > 2 and parts[2] else default_hours
        except ValueError:
            hours = default_hours

        topics.append({
            "name": name,
            "difficulty": difficulty,
            "hours": max(0.5, hours),
        })

    return topics


def read_uploaded_file(uploaded_file):
    if uploaded_file is None:
        return []

    content = uploaded_file.getvalue().decode("utf-8-sig", errors="replace")

    if uploaded_file.name.lower().endswith(".csv"):
        try:
            dataframe = pd.read_csv(uploaded_file)
            columns = {
                str(column).lower().strip(): column
                for column in dataframe.columns
            }

            name_column = next(
                (
                    columns[key]
                    for key in ("topic", "name", "subject")
                    if key in columns
                ),
                dataframe.columns[0],
            )

            lines = []

            for _, row in dataframe.iterrows():
                name = str(row[name_column]).strip()
                difficulty = (
                    str(row[columns["difficulty"]])
                    if "difficulty" in columns
                    else "Medium"
                )
                hours = (
                    str(row[columns["hours"]])
                    if "hours" in columns
                    else ""
                )
                lines.append(f"{name} | {difficulty} | {hours}")

            return parse_topics("\n".join(lines))

        except (ValueError, IndexError, KeyError, pd.errors.ParserError):
            pass

    return parse_topics(content)


def build_plan(topics, start_date, exam_date, daily_hours, include_mocks):
    """Schedule study sessions, revision, and optional mock tests."""
    number_of_days = (exam_date - start_date).days

    if number_of_days <= 0 or not topics:
        return []

    days = [
        start_date + timedelta(days=index)
        for index in range(number_of_days)
    ]

    mock_days = set()
    if include_mocks and number_of_days >= 7:
        mock_count = min(2, number_of_days // 7)
        mock_days = set(days[-mock_count:])

    revision_days = set()
    if number_of_days >= 4:
        revision_index = -(len(mock_days) + 1)
        revision_days.add(days[revision_index])

    study_days = [
        day for day in days
        if day not in mock_days and day not in revision_days
    ]

    if not study_days:
        study_days = days

    daily_load = {day: 0.0 for day in days}
    assignments = {day: [] for day in days}
    sessions = []

    difficulty_order = {"Hard": 0, "Medium": 1, "Easy": 2}
    sorted_topics = sorted(
        topics,
        key=lambda topic: difficulty_order.get(topic["difficulty"], 1),
    )

    for topic in sorted_topics:
        total_hours = float(topic["hours"])
        session_count = max(
            1,
            int((total_hours + daily_hours - 0.01) // daily_hours),
        )
        session_hours = total_hours / session_count

        for index in range(session_count):
            label = topic["name"]
            if session_count > 1:
                label += f" · Part {index + 1}"

            sessions.append({
                "topic": topic["name"],
                "label": label,
                "kind": "Study",
                "hours": round(session_hours, 1),
                "key": f"{topic['name']}:{index + 1}",
            })

    for session in sessions:
        available_days = [
            day for day in study_days
            if daily_load[day] + session["hours"] <= daily_hours + 0.01
        ]

        if not available_days:
            available_days = study_days

        chosen_day = min(
            available_days,
            key=lambda day: (daily_load[day], day),
        )
        assignments[chosen_day].append(session)
        daily_load[chosen_day] += session["hours"]

    for day in days:
        if day in revision_days:
            assignments[day].append({
                "topic": "All topics",
                "label": "Review notes and mistakes",
                "kind": "Revision",
                "hours": min(1.0, daily_hours),
                "key": f"revision:{day.isoformat()}",
            })

        if day in mock_days:
            assignments[day].append({
                "topic": "Practice exam",
                "label": "Timed mock test + review",
                "kind": "Mock test",
                "hours": min(2.0, daily_hours),
                "key": f"mock:{day.isoformat()}",
            })

        if not assignments[day]:
            assignments[day].append({
                "topic": "Quick recall",
                "label": "Flashcards or quick review",
                "kind": "Revision",
                "hours": 0.5,
                "key": f"recall:{day.isoformat()}",
            })

    return [
        {
            "date": day.isoformat(),
            "sessions": assignments[day],
        }
        for day in days
    ]


def make_ics(plan):
    """Create an iCalendar file with one event for each study session."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Smart Study Planner//EN",
        "CALSCALE:GREGORIAN",
    ]

    for day_entry in plan:
        event_date = date.fromisoformat(day_entry["date"])

        for index, session in enumerate(day_entry["sessions"]):
            start_time = datetime.combine(event_date, time(17, 0))
            start_time += timedelta(minutes=90 * index)
            end_time = start_time + timedelta(
                minutes=max(30, int(session["hours"] * 60))
            )

            summary = f"{session['kind']}: {session['label']}"
            summary = summary.replace(",", r"\,").replace(";", r"\;")

            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{session['key'].replace(' ', '-')}@studyplan",
                f"DTSTAMP:{datetime.utcnow():%Y%m%dT%H%M%SZ}",
                f"DTSTART:{start_time:%Y%m%dT%H%M%S}",
                f"DTEND:{end_time:%Y%m%dT%H%M%S}",
                f"SUMMARY:{summary}",
                "END:VEVENT",
            ])

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def get_gemini_tips(topics, api_key, model):
    prompt = (
        "Give 5 short, practical study tips for this syllabus. "
        "Return only a JSON array of strings: "
        + json.dumps([topic["name"] for topic in topics])
    )

    request_body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
    }).encode("utf-8")

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )

    request = urllib.request.Request(
        url,
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read())

    answer = result["candidates"][0]["content"]["parts"][0]["text"]
    answer = answer.strip().replace("```json", "").replace("```", "")
    return json.loads(answer)


with st.sidebar:
    st.markdown(
        """
        <div style="text-align:center;padding:16px 0 28px">
            <div style="font-size:48px">🎓</div>
            <h2>Smart Study Planner</h2>
            <p>Plan · Study · Succeed</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    page = st.radio(
        "Menu",
        ["Dashboard", "Track Progress", "Upcoming Exams", "Settings"],
        label_visibility="collapsed",
    )
    st.markdown("---")
    st.caption("Dream big, study smart! 📚")


today = date.today()
all_sessions = [
    session
    for day in st.session_state.plan
    for session in day["sessions"]
]
completed_count = sum(
    session["key"] in st.session_state.done
    for session in all_sessions
)
progress = (
    round(completed_count * 100 / len(all_sessions))
    if all_sessions
    else 0
)


if page == "Dashboard":
    st.markdown(
        f"""
        <div class="hero">
            <h1>Hello, Student! 👋</h1>
            <p>Let’s create your perfect study plan today.</p>
            <b>📅 {today.strftime('%b %d, %Y')} · Study smarter, one day at a time</b>
        </div>
        """,
        unsafe_allow_html=True,
    )

    form_column, schedule_column, summary_column = st.columns(
        [1.05, 1.55, 0.9],
        gap="medium",
    )

    with form_column:
        st.markdown(
            "<div class='card'><h3>✨ Create Study Plan</h3></div>",
            unsafe_allow_html=True,
        )

        input_method = st.radio(
            "Add syllabus",
            ["Paste topics", "Upload file"],
            horizontal=True,
        )

        if input_method == "Paste topics":
            raw_topics = st.text_area(
                "One topic per line",
                placeholder=(
                    "Topic | Difficulty | Hours\n"
                    "Cell Structure | Medium | 2\n"
                    "Genetics | Hard | 3\n"
                    "Ecology | Easy | 1"
                ),
                height=145,
            )
            parsed_topics = parse_topics(raw_topics)
        else:
            uploaded_file = st.file_uploader(
                "Upload a .txt or .csv file",
                type=["txt", "csv"],
            )
            parsed_topics = read_uploaded_file(uploaded_file)

        exam_date = st.date_input(
            "Exam date",
            value=today + timedelta(days=14),
            min_value=today + timedelta(days=1),
        )
        daily_hours = st.slider("Daily study hours", 1, 12, 3)
        include_mocks = st.toggle("Include mock tests", value=True)

        if st.button(
            "✨ Generate / Rebuild Plan",
            type="primary",
            use_container_width=True,
        ):
            if not parsed_topics:
                st.error("Add at least one topic first.")
            else:
                st.session_state.topics = parsed_topics
                st.session_state.plan = build_plan(
                    parsed_topics,
                    today,
                    exam_date,
                    daily_hours,
                    include_mocks,
                )
                st.session_state.done = set()
                st.rerun()

        if st.session_state.topics:
            st.caption(f"{len(st.session_state.topics)} topics loaded")

    with schedule_column:
        st.markdown("### 🗓️ Your Daily Study Plan")
        plan = st.session_state.plan

        if plan:
            upcoming_days = [
                day for day in plan
                if date.fromisoformat(day["date"]) >= today
            ]

            if upcoming_days:
                selected_date = st.selectbox(
                    "Choose a day",
                    [day["date"] for day in upcoming_days],
                    format_func=lambda value: date.fromisoformat(value).strftime(
                        "%A, %b %d"
                    ),
                )

                selected_day = next(
                    day for day in plan if day["date"] == selected_date
                )

                for session in selected_day["sessions"]:
                    checkbox_key = "check_" + session["key"]
                    is_complete = st.checkbox(
                        f"{session['label']} · {session['hours']} hr — {session['kind']}",
                        value=session["key"] in st.session_state.done,
                        key=checkbox_key,
                    )

                    if is_complete:
                        st.session_state.done.add(session["key"])
                    else:
                        st.session_state.done.discard(session["key"])
            else:
                st.success("Your scheduled study days are complete!")

            st.download_button(
                "⬇️ Download calendar (.ics)",
                make_ics(plan),
                file_name="study-plan.ics",
                mime="text/calendar",
                use_container_width=True,
            )
        else:
            st.info("Add topics and an exam date to create your plan.")

    with summary_column:
        st.markdown("### 📊 Study Progress")
        st.metric("Completed", f"{progress}%")
        st.progress(progress / 100)
        st.caption(
            f"{completed_count} done · "
            f"{len(all_sessions) - completed_count} remaining"
        )

        st.markdown("### 📌 Plan Summary")
        if plan:
            st.metric("Topics", len(st.session_state.topics))
            st.metric("Days planned", len(plan))
            exam_day = date.fromisoformat(plan[-1]["date"]) + timedelta(days=1)
            st.caption(f"Exam: {exam_day.strftime('%b %d, %Y')}")

    feature_column, tip_column = st.columns(2)

    with feature_column:
        st.markdown(
            "<div class='card'><h3>⭐ Quick Features</h3>"
            "📈 Track progress　　🗓️ View schedule　　🎯 Build good habits</div>",
            unsafe_allow_html=True,
        )

    with tip_column:
        st.markdown(
            "<div class='tip'>💡 Motivational Tip<br>"
            "Small steps every day lead to big results!</div>",
            unsafe_allow_html=True,
        )


elif page == "Track Progress":
    st.title("📈 Track Your Progress")

    if not st.session_state.plan:
        st.info("Generate a plan first to track your progress.")
    else:
        metric_columns = st.columns(3)
        metric_columns[0].metric("Complete", f"{progress}%")
        metric_columns[1].metric("Finished", completed_count)
        metric_columns[2].metric(
            "Remaining",
            len(all_sessions) - completed_count,
        )

        st.progress(progress / 100)

        rows = []
        for day in st.session_state.plan:
            for session in day["sessions"]:
                rows.append({
                    "Date": day["date"],
                    "Session": session["label"],
                    "Type": session["kind"],
                    "Hours": session["hours"],
                    "Status": (
                        "Completed"
                        if session["key"] in st.session_state.done
                        else "Pending"
                    ),
                })

        dataframe = pd.DataFrame(rows)
        dataframe["Completed count"] = (
            dataframe["Status"] == "Completed"
        ).astype(int)
        dataframe["Pending count"] = (
            dataframe["Status"] == "Pending"
        ).astype(int)

        st.subheader("Sessions by day")
        chart_data = dataframe.groupby("Date")[
            ["Completed count", "Pending count"]
        ].sum()
        st.bar_chart(chart_data)

        st.dataframe(
            dataframe.drop(columns=["Completed count", "Pending count"]),
            use_container_width=True,
            hide_index=True,
        )

        if st.button("Reset completed sessions"):
            st.session_state.done = set()
            st.rerun()


elif page == "Upcoming Exams":
    st.title("🗓️ Upcoming Exam Schedule")

    if not st.session_state.plan:
        st.info("Generate a plan to see your schedule.")
    else:
        for day in st.session_state.plan:
            planned_date = date.fromisoformat(day["date"])

            if planned_date >= today:
                with st.expander(
                    planned_date.strftime("%A, %B %d, %Y"),
                    expanded=planned_date == today,
                ):
                    for session in day["sessions"]:
                        marker = (
                            "✅"
                            if session["key"] in st.session_state.done
                            else "⬜"
                        )
                        st.write(
                            f"{marker} **{session['kind']}** — "
                            f"{session['label']} ({session['hours']} hr)"
                        )

        st.download_button(
            "⬇️ Download calendar (.ics)",
            make_ics(st.session_state.plan),
            file_name="study-plan.ics",
            mime="text/calendar",
        )


else:
    st.title("⚙️ Settings")
    st.subheader("Optional Gemini study tips")
    st.write(
        "Enter a Gemini API key for short, syllabus-specific tips. "
        "The key is used only for this request."
    )

    api_key = st.text_input(
        "Gemini API key",
        value=os.getenv("GEMINI_API_KEY", ""),
        type="password",
    )
    model = st.text_input("Gemini model", value="gemini-2.0-flash")

    if st.button(
        "✨ Get study tips",
        type="primary",
        disabled=not st.session_state.topics,
    ):
        if not api_key:
            st.warning("Enter an API key first.")
        else:
            try:
                with st.spinner("Getting tips..."):
                    tips = get_gemini_tips(
                        st.session_state.topics,
                        api_key,
                        model,
                    )

                for tip in tips:
                    st.markdown(f"- {tip}")

            except Exception as error:
                st.error(f"Could not get tips: {error}")

    st.subheader("Your topics")

    if st.session_state.topics:
        st.dataframe(
            pd.DataFrame(st.session_state.topics),
            use_container_width=True,
            hide_index=True,
        )

        if st.button("Clear plan and topics"):
            st.session_state.topics = []
            st.session_state.plan = []
            st.session_state.done = set()
            st.rerun()
    else:
        st.caption("No topics added yet.")