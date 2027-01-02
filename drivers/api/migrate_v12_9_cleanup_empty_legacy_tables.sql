-- migrate_v12_9_cleanup_empty_legacy_tables.sql — Safe Cleanup of Confirmed 0-Row Orphan Tables
-- Verified on LIVE (2027-01-02): `migration_log` has 0 rows and 0 code references.
-- Non-empty backups (`cognitive_memories_backup_1789697219` with ~195k rows) and decoupled
-- app tables (`project_tasks`, `project_reminders`, `system_alarms`, `voice_tracing_logs`)
-- are intentionally PRESERVED until explicit owner archival decision.

DROP TABLE IF EXISTS migration_log;
