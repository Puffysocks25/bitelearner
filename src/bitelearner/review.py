from datetime import datetime, timedelta, timezone


def schedule_review(db, review_id, correct):
    row=db.conn.execute("SELECT interval_days,repetitions,lapses FROM review_cards WHERE id=?",(review_id,)).fetchone()
    if not row: return
    interval,reps,lapses=row
    if correct:
        reps+=1
        interval=1 if reps==1 else max(2,round(interval*2.2))
    else:
        reps=0; lapses+=1; interval=1
    due=(datetime.now(timezone.utc)+timedelta(days=interval)).isoformat()
    db.update_review(review_id,due,interval,reps,lapses)
