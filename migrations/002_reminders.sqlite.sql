ALTER TABLE tasks ADD COLUMN reminder_revision INTEGER NOT NULL DEFAULT 0;
-- next-statement
CREATE TABLE reminder_control (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL DEFAULT 'off' CHECK(mode IN ('off','shadow','normal_only','owner_pilot','limited')), version INTEGER NOT NULL DEFAULT 0);
-- next-statement
INSERT INTO reminder_control(id,mode) VALUES(1,'off');
-- next-statement
CREATE TABLE reminder_preferences (user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, enabled INTEGER NOT NULL DEFAULT 0, calls_enabled INTEGER NOT NULL DEFAULT 0, consent_version TEXT, consent_at BIGINT, zone TEXT NOT NULL DEFAULT 'UTC', minute INTEGER NOT NULL DEFAULT 1080, delay_seconds INTEGER NOT NULL DEFAULT 1800, blocked_json TEXT NOT NULL DEFAULT '[]', busy_until BIGINT NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE TABLE reminder_devices (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, token_hash TEXT NOT NULL UNIQUE, fcm TEXT NOT NULL, auth_version INTEGER NOT NULL, generation TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, capabilities TEXT NOT NULL, created_at BIGINT NOT NULL, last_seen BIGINT NOT NULL);
-- next-statement
CREATE TABLE reminder_pairs (id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, secret_hash TEXT NOT NULL, fcm TEXT NOT NULL, expires BIGINT NOT NULL, user_id TEXT REFERENCES users(id) ON DELETE CASCADE, auth_version INTEGER, approved INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE TABLE reminder_task_settings (task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, armed INTEGER NOT NULL DEFAULT 0, minute INTEGER NOT NULL DEFAULT 1080, snoozed_until BIGINT NOT NULL DEFAULT 0, calls_used INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE TABLE reminder_cycles (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL, task_ref TEXT NOT NULL, revision INTEGER NOT NULL, generation INTEGER NOT NULL, pref_version INTEGER NOT NULL, remind_at BIGINT NOT NULL, due_at BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'planned', posted_at BIGINT, ack_at BIGINT, UNIQUE(user_id,task_ref,revision,generation));
-- next-statement
CREATE TABLE reminder_jobs (id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES reminder_cycles(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK(kind IN ('normal','call')), run_at BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', lease_owner TEXT, lease_until BIGINT NOT NULL DEFAULT 0, fence INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, reason TEXT);
-- next-statement
CREATE TABLE reminder_deliveries (id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES reminder_cycles(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, device_id TEXT NOT NULL REFERENCES reminder_devices(id) ON DELETE CASCADE, issued BIGINT NOT NULL, expires BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved', UNIQUE(cycle_id,device_id));
-- next-statement
CREATE TABLE reminder_invitations (id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL UNIQUE REFERENCES reminder_cycles(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, device_id TEXT NOT NULL REFERENCES reminder_devices(id) ON DELETE CASCADE, task_ref TEXT NOT NULL, issued BIGINT NOT NULL, expires BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved', lease_until BIGINT NOT NULL DEFAULT 0, playback_until BIGINT NOT NULL DEFAULT 0, cancel_pending INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE INDEX reminder_jobs_due ON reminder_jobs(state,run_at,lease_until);
-- next-statement
CREATE INDEX reminder_calls_user_time ON reminder_invitations(user_id,issued);
-- next-statement
CREATE INDEX reminder_calls_task ON reminder_invitations(user_id,task_ref);
-- next-statement
CREATE INDEX reminder_devices_user ON reminder_devices(user_id,revoked);
-- next-statement
CREATE INDEX reminder_cycles_task ON reminder_cycles(task_ref,state);
-- next-statement
CREATE TRIGGER reminder_task_update AFTER UPDATE OF title,description,project,due_date,priority,status,parent_task_id,updated_at ON tasks BEGIN
UPDATE tasks SET reminder_revision=OLD.reminder_revision+1 WHERE id=NEW.id;
UPDATE reminder_task_settings SET armed=0 WHERE task_id=NEW.id;
UPDATE reminder_cycles SET state='cancelled' WHERE task_ref=OLD.id AND user_id=OLD.user_id AND state NOT IN ('acked','cancelled');
UPDATE reminder_jobs SET state='cancelled',reason='task_changed' WHERE cycle_id IN (SELECT id FROM reminder_cycles WHERE task_ref=OLD.id AND user_id=OLD.user_id) AND state IN ('pending','leased');
UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE task_ref=OLD.id AND user_id=OLD.user_id AND state IN ('reserved','sent','unknown','ringing','answered');
END;
-- next-statement
CREATE TRIGGER reminder_task_delete BEFORE DELETE ON tasks BEGIN
UPDATE reminder_cycles SET state='cancelled' WHERE task_ref=OLD.id AND user_id=OLD.user_id AND state NOT IN ('acked','cancelled');
UPDATE reminder_jobs SET state='cancelled',reason='task_changed' WHERE cycle_id IN (SELECT id FROM reminder_cycles WHERE task_ref=OLD.id AND user_id=OLD.user_id) AND state IN ('pending','leased');
UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE task_ref=OLD.id AND user_id=OLD.user_id AND state IN ('reserved','sent','unknown','ringing','answered');
END;
-- next-statement
CREATE TRIGGER reminder_user_revoked AFTER UPDATE OF auth_version,deleted_at ON users WHEN OLD.auth_version != NEW.auth_version OR OLD.deleted_at IS NOT NEW.deleted_at BEGIN
UPDATE reminder_devices SET revoked=1 WHERE user_id=NEW.id;
DELETE FROM reminder_pairs WHERE user_id=NEW.id;
UPDATE reminder_preferences SET calls_enabled=0,version=version+1 WHERE user_id=NEW.id;
UPDATE reminder_task_settings SET armed=0 WHERE user_id=NEW.id;
UPDATE reminder_cycles SET state='cancelled' WHERE user_id=NEW.id AND state NOT IN ('acked','cancelled');
UPDATE reminder_jobs SET state='cancelled',reason='auth_revoked' WHERE cycle_id IN (SELECT id FROM reminder_cycles WHERE user_id=NEW.id) AND state IN ('pending','leased');
UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE user_id=NEW.id AND state IN ('reserved','sent','unknown','ringing','answered');
END;
