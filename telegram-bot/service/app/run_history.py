"""Read existing bot runs and delivery receipts for a CRM user."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BotInstance, Contact, Sequence, SequenceRun, SequenceStep, SequenceVersion, StepDelivery


def user_run_history(session: Session, user_id: str) -> list[dict]:
    rows = session.execute(
        select(SequenceRun, SequenceVersion, Sequence, BotInstance.code, SequenceStep, StepDelivery)
        .select_from(SequenceRun)
        .join(Contact, Contact.id == SequenceRun.contact_id)
        .join(BotInstance, BotInstance.id == Contact.bot_instance_id)
        .join(SequenceVersion, SequenceVersion.id == SequenceRun.sequence_version_id)
        .join(Sequence, Sequence.id == SequenceVersion.sequence_id)
        .outerjoin(SequenceStep, SequenceStep.sequence_version_id == SequenceVersion.id)
        .outerjoin(
            StepDelivery,
            (StepDelivery.run_id == SequenceRun.id) & (StepDelivery.step_key == SequenceStep.step_key),
        )
        .where(Contact.user_id == user_id)
        .order_by(
            SequenceRun.started_at.desc(), SequenceRun.id.desc(),
            SequenceStep.position, StepDelivery.created_at, StepDelivery.id,
        )
    )
    runs: dict[str, dict] = {}
    steps: dict[tuple[str, str], dict] = {}
    for run, version, sequence, bot_code, step, delivery in rows:
        if run.id not in runs:
            runs[run.id] = {
                "run_id": run.id,
                "contact_id": run.contact_id,
                "bot_code": bot_code,
                "platform": "max" if bot_code == "max" else "telegram",
                "sequence_code": sequence.code,
                "sequence_name": sequence.name,
                "sequence_version_id": version.id,
                "sequence_version": version.version_no,
                "status": run.status,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "current_step_key": run.current_step_key,
                "next_action_at": run.next_action_at,
                "time_scale": run.time_scale,
                "steps": [],
            }
        if step is None:
            continue
        key = (run.id, step.step_key)
        if key not in steps:
            steps[key] = {
                "step_key": step.step_key,
                "position": step.position,
                "kind": step.kind,
                "label": step.label,
                "enabled": step.enabled,
                "deliveries": [],
                # Personal links are reused per account. They do not identify a step.
                "observed_clicks": None,
            }
            runs[run.id]["steps"].append(steps[key])
        if delivery is not None:
            snapshot = delivery.payload_snapshot or {}
            steps[key]["deliveries"].append({
                "delivery_id": delivery.id,
                "status": delivery.status,
                "attempt_count": delivery.attempt_count,
                "platform_message_id": delivery.platform_message_id,
                "target_platform": snapshot.get("target_platform"),
                "target_contact_id": snapshot.get("target_contact_id"),
                "error_code": delivery.error_code,
                "created_at": delivery.created_at,
                "scheduled_at": delivery.scheduled_at,
                "sent_at": delivery.sent_at,
            })
    return list(runs.values())
