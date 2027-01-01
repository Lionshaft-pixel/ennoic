# Dedicated owner-pilot FCM sender

Normal reminder delivery keeps using `ENNOIC_REMINDER_FIREBASE_PROJECT` and
`ENNOIC_REMINDER_FCM_CREDENTIALS`.

The owner-pilot runtime uses these Render settings:

- `ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT=ennoic-test`
- `ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS=/etc/secrets/fcm-owner-pilot.json`

The credential setting is a mounted service-account JSON file path. In runtime
`owner_pilot`, the backend selects only these dedicated settings and checks the
credential project and the expected owner-pilot service-account identity before
sending. Missing files, project mismatches and other service accounts fail
closed. Other reminder modes continue to use the normal sender settings.
