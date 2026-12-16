// PostgreSQL SQL/PLpgSQL verification in an isolated WASM engine, no server access.
// This does not replace multi-session psycopg/PostgreSQL concurrency validation.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
let PGlite;
try {({PGlite}=require('../instance/reminder-integration/pg-sql-check/node_modules/@electric-sql/pglite'));}catch{}
test('PostgreSQL migration, transactional rollback, revisions, cancellation and purge',{skip:!PGlite},async()=>{
  const db=new PGlite();
  try{
    await db.exec(`CREATE TABLE users(id TEXT PRIMARY KEY,email_verified INTEGER DEFAULT 1,auth_version INTEGER DEFAULT 0,deleted_at TEXT);
      CREATE TABLE tasks(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),title TEXT,description TEXT,project TEXT,due_date TEXT,priority TEXT,status TEXT,parent_task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,created_at TEXT,updated_at TEXT);`);
    const source=fs.readFileSync(path.join(__dirname,'../migrations/002_reminders.postgres.sql'),'utf8');
    await db.exec('BEGIN');await db.exec(source);await db.exec('ROLLBACK');
    assert.equal((await db.query("SELECT column_name FROM information_schema.columns WHERE table_name='tasks' AND column_name='reminder_revision'")).rows.length,0);
    await db.exec(source);
    await db.exec(`INSERT INTO users(id) VALUES('owner'),('other');
      INSERT INTO tasks(id,user_id,title,status,due_date) VALUES('task','owner','Fixture','open','2026-12-16');
      INSERT INTO reminder_preferences(user_id,enabled,calls_enabled) VALUES('owner',1,1);
      INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES('device','owner','fixture-hash','fixture-cipher',0,'g','{}',1,1);
      INSERT INTO reminder_task_settings(task_id,user_id,armed) VALUES('task','owner',1);
      INSERT INTO reminder_cycles(id,user_id,task_id,task_ref,revision,generation,pref_version,remind_at,due_at) VALUES('cycle','owner','task','task',0,0,0,1,2);
      INSERT INTO reminder_jobs(id,cycle_id,kind,run_at) VALUES('job','cycle','call',3);
      INSERT INTO reminder_invitations(id,cycle_id,user_id,device_id,task_ref,issued,expires,state,lease_until) VALUES('invite','cycle','owner','device','task',3,33,'ringing',8);
      UPDATE tasks SET due_date='2026-12-20' WHERE id='task';`);
    assert.equal((await db.query("SELECT reminder_revision FROM tasks WHERE id='task'")).rows[0].reminder_revision,1);
    assert.equal((await db.query("SELECT armed FROM reminder_task_settings WHERE task_id='task'")).rows[0].armed,0);
    assert.equal((await db.query("SELECT state FROM reminder_jobs WHERE id='job'")).rows[0].state,'cancelled');
    assert.equal((await db.query("SELECT state FROM reminder_invitations WHERE id='invite'")).rows[0].state,'cancelled');
    await db.exec("DELETE FROM tasks WHERE id='task'");
    assert.equal((await db.query("SELECT task_id FROM reminder_cycles WHERE id='cycle'")).rows[0].task_id,null);
    assert.equal((await db.query("SELECT COUNT(*) AS n FROM reminder_invitations WHERE user_id='owner'")).rows[0].n,1);
    await db.exec("UPDATE users SET auth_version=auth_version+1 WHERE id='owner'");
    assert.equal((await db.query("SELECT revoked FROM reminder_devices WHERE id='device'")).rows[0].revoked,1);
    await db.exec("DELETE FROM users WHERE id='owner'");
    assert.equal((await db.query('SELECT * FROM reminder_devices')).rows.length,0);
    assert.equal((await db.query("SELECT id FROM users WHERE id='other'")).rows.length,1);
  }finally{await db.close();}
});
