"""What a deploy carries from stage to stage."""

from __future__ import annotations

import dataclasses
import sys
import time

from pipeline.manifest import Manifest
from pipeline.settings import Settings


@dataclasses.dataclass
class Artifact:
    bucket: str
    key: str
    sha256: str          # base64, as Lambda reports CodeSha256
    size: int


@dataclasses.dataclass
class Context:
    service: str
    manifest: Manifest
    settings: Settings
    release_id: str
    owner: str                          # this deploy's lock owner token
    options: dict = dataclasses.field(default_factory=dict)
    artifact: Artifact | None = None
    config: dict | None = None          # resolved configuration of this release
    config_hash: str | None = None
    version: str | None = None          # the Lambda version this release publishes
    previous_version: str | None = None  # what the live alias pointed at before this deploy
    results: list = dataclasses.field(default_factory=list)   # one entry per stage that ran
    started: float = dataclasses.field(default_factory=time.monotonic)

    @property
    def function(self) -> str:
        return self.service

    @property
    def environment(self) -> str:
        return self.settings.environment

    def log(self, message: str) -> None:
        print(f"[{self.service} {self.release_id}] {message}", file=sys.stderr, flush=True)
