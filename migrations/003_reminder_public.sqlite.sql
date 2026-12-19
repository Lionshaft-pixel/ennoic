ALTER TABLE tasks ADD COLUMN due_time TEXT;
-- next-statement
DROP TRIGGER reminder_task_update;
-- next-statement
DROP TRIGGER reminder_task_delete;
-- next-statement
DROP TRIGGER reminder_user_revoked;
-- next-statement
ALTER TABLE reminder_preferences ADD COLUMN intensity TEXT NOT NULL DEFAULT 'balanced';
-- next-statement
ALTER TABLE reminder_cycles ADD COLUMN warning_posted_at BIGINT;
-- next-statement
ALTER TABLE reminder_cycles ADD COLUMN next_call_at BIGINT;
-- next-statement
ALTER TABLE reminder_cycles ADD COLUMN conversation_id TEXT;
-- next-statement
ALTER TABLE reminder_jobs ADD COLUMN stage INTEGER NOT NULL DEFAULT 0;
-- next-statement
ALTER TABLE reminder_jobs ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1;
-- next-statement
ALTER TABLE reminder_devices ADD COLUMN fcm_hash TEXT;
-- next-statement
ALTER TABLE reminder_task_settings ADD COLUMN opt_out INTEGER NOT NULL DEFAULT 0;
-- next-statement
CREATE TABLE reminder_episodes (user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,task_ref TEXT NOT NULL,episode_key TEXT NOT NULL,calls_used INTEGER NOT NULL DEFAULT 0,declined INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(user_id,task_ref,episode_key));
-- next-statement
CREATE TABLE reminder_enrollments (id TEXT PRIMARY KEY,secret_hash TEXT NOT NULL,token_hash TEXT NOT NULL,fcm TEXT NOT NULL,fcm_hash TEXT NOT NULL,capabilities TEXT NOT NULL,zone TEXT NOT NULL,expires BIGINT NOT NULL,user_id TEXT REFERENCES users(id) ON DELETE CASCADE,auth_version INTEGER,device_id TEXT REFERENCES reminder_devices(id) ON DELETE SET NULL);
-- next-statement
CREATE TABLE reminder_events (id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,cycle_id TEXT REFERENCES reminder_cycles(id) ON DELETE CASCADE,conversation_id TEXT,kind TEXT NOT NULL,text TEXT NOT NULL,created_at BIGINT NOT NULL,published INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE TABLE reminder_content (cycle_id TEXT PRIMARY KEY REFERENCES reminder_cycles(id) ON DELETE CASCADE,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,state TEXT NOT NULL DEFAULT 'building',text_cipher TEXT NOT NULL DEFAULT '',audio_cipher TEXT NOT NULL DEFAULT '',audio_bytes INTEGER NOT NULL DEFAULT 0,followup_seconds INTEGER NOT NULL DEFAULT 1800,call_seconds INTEGER NOT NULL DEFAULT 900,created_at BIGINT NOT NULL);
-- next-statement
CREATE TABLE reminder_generation_budget (user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,day TEXT NOT NULL,used INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(user_id,day));
-- next-statement
CREATE TABLE reminder_preference_proposals (id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,conversation_id TEXT NOT NULL,changes TEXT NOT NULL,preference_version INTEGER NOT NULL,expires BIGINT NOT NULL,confirmed INTEGER NOT NULL DEFAULT 0);
-- next-statement
CREATE INDEX reminder_events_pending ON reminder_events(published,created_at);
-- next-statement
CREATE INDEX reminder_enrollments_expiry ON reminder_enrollments(expires);
-- next-statement
CREATE INDEX reminder_content_user ON reminder_content(user_id,created_at);
-- next-statement
CREATE INDEX reminder_cycles_user_revision ON reminder_cycles(user_id,task_ref,revision,pref_version);
-- next-statement
CREATE INDEX reminder_devices_fcm_hash ON reminder_devices(fcm_hash,revoked);
-- next-statement
CREATE TABLE reminder_deliveries_public (id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES reminder_cycles(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, device_id TEXT NOT NULL REFERENCES reminder_devices(id) ON DELETE CASCADE, issued BIGINT NOT NULL, expires BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved', stage INTEGER NOT NULL DEFAULT 0,UNIQUE(cycle_id,device_id,stage));
-- next-statement
INSERT INTO reminder_deliveries_public SELECT *, 0 FROM reminder_deliveries;
-- next-statement
DROP TABLE reminder_deliveries;
-- next-statement
ALTER TABLE reminder_deliveries_public RENAME TO reminder_deliveries;
-- next-statement
CREATE TABLE reminder_invitations_public (id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES reminder_cycles(id) ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, device_id TEXT NOT NULL REFERENCES reminder_devices(id) ON DELETE CASCADE, task_ref TEXT NOT NULL, issued BIGINT NOT NULL, expires BIGINT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved', lease_until BIGINT NOT NULL DEFAULT 0, playback_until BIGINT NOT NULL DEFAULT 0, cancel_pending INTEGER NOT NULL DEFAULT 0,attempt INTEGER NOT NULL DEFAULT 1,UNIQUE(cycle_id,attempt));
-- next-statement
INSERT INTO reminder_invitations_public SELECT *, 1 FROM reminder_invitations;
-- next-statement
DROP TABLE reminder_invitations;
-- next-statement
ALTER TABLE reminder_invitations_public RENAME TO reminder_invitations;
-- next-statement
CREATE TRIGGER reminder_task_update AFTER UPDATE OF title,description,project,due_date,due_time,priority,status,parent_task_id,updated_at ON tasks BEGIN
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
-- next-statement
CREATE INDEX reminder_calls_user_time ON reminder_invitations(user_id,issued);
-- next-statement
CREATE INDEX reminder_calls_task ON reminder_invitations(user_id,task_ref);

-- next-statement
CREATE TABLE reminder_task_origins(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,conversation_id TEXT NOT NULL);

-- next-statement
ALTER TABLE reminder_cycles ADD COLUMN episode_key TEXT;
-- next-statement
ALTER TABLE reminder_cycles ADD COLUMN escalation_allowed INTEGER NOT NULL DEFAULT 1;

-- next-statement
CREATE TABLE reminder_snoozes(delivery_id TEXT PRIMARY KEY REFERENCES reminder_deliveries(id) ON DELETE CASCADE,cycle_id TEXT NOT NULL REFERENCES reminder_cycles(id) ON DELETE CASCADE);
