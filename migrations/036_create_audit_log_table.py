"""Peewee migrations -- 036_create_audit_log_table.py.

Black Star: who signed in, viewed footage or incidents, or changed people,
users or settings. Written by frigate/blackstar_audit.py.
"""

import peewee as pw

SQL = pw.SQL


def migrate(migrator, database, fake=False, **kwargs):
    migrator.sql(
        """
        CREATE TABLE IF NOT EXISTS "auditlog" (
            "id" INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            "timestamp" REAL NOT NULL,
            "user" VARCHAR(100) NOT NULL,
            "role" VARCHAR(100) NOT NULL,
            "ip" VARCHAR(45) NOT NULL,
            "action" VARCHAR(40) NOT NULL,
            "target" VARCHAR(255) NOT NULL,
            "detail" TEXT NOT NULL,
            "result" VARCHAR(10) NOT NULL
        )
        """
    )
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "auditlog_timestamp" ON "auditlog" ("timestamp")'
    )
    migrator.sql('CREATE INDEX IF NOT EXISTS "auditlog_user" ON "auditlog" ("user")')


def rollback(migrator, database, fake=False, **kwargs):
    pass
