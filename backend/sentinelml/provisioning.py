"""Idempotent provisioning of SentinelML folders, secrets and database schemas."""
from __future__ import annotations

import logging
from sentinelml.catalog_database import CatalogDatabase
from sentinelml.errors import ConfigurationError
from sentinelml.project_database import ProjectDatabase
from sentinelml.secrets_store import SANDBOX_TOKEN, SESSION_KEY, read_or_create_secret
from sentinelml.settings import Settings

log = logging.getLogger("sentinelml.provisioning")


def provision_system(settings: Settings) -> CatalogDatabase:
    """Create whatever is missing and leave existing data untouched. Safe to run repeatedly."""
    for directory in (settings.data_dir, settings.database.directory, settings.secrets_dir, settings.uploads_dir,
                      settings.sandbox_jobs_dir, settings.logging.directory):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ConfigurationError([f"Cannot create folder {directory}: {error}"]) from error
    for secret_name in (SESSION_KEY, SANDBOX_TOKEN):
        read_or_create_secret(settings.secrets_dir, secret_name)

    catalog = CatalogDatabase(settings.database.catalog_path, settings.database.auto_setup)
    projects = catalog.list_projects()
    for project in projects:
        ProjectDatabase(settings.database.project_path(project["id"]), settings.database.auto_setup)
    log.info("Database ready at %s (%d project(s))", settings.database.catalog_path, len(projects))
    return catalog
