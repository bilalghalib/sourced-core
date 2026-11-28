"""Project settings and frame files (YAML), including author + declared aim."""

from __future__ import annotations

import pathlib
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field

from .models import SourceKind, UseScope

PickMode = Literal["one", "many"]
JudgeKind = Literal["local", "fast", "llm", "cascade"]
ConfirmKind = Literal["nobody", "researcher", "person"]


class LabelSpec(BaseModel):
    name: str
    value_type: Optional[str] = None
    description: str = ""


class Frame(BaseModel):
    """The fixed list of labels + explicit author aim for an activity or research run."""

    name: str = ""
    author: str = ""
    aim: str = ""
    default_move: str = ""
    # None preserves legacy frames that defer all redirect choices to the host.
    allowed_redirects: Optional[list[str]] = None
    pick: PickMode = "many"
    labels: list[LabelSpec] = Field(default_factory=list)

    @property
    def label_names(self) -> list[str]:
        return [item.name for item in self.labels]


class Settings(BaseModel):
    """One settings file per project."""

    name: str
    source: SourceKind = "text"
    frame: str = ""
    judge: JudgeKind = "llm"
    confirm: ConfirmKind = "researcher"
    use: UseScope = "private"
    store: str = "./sourced.db"


def parse_frame_dict(data: dict[str, Any]) -> Frame:
    parsed: list[LabelSpec] = []
    for entry in data.get("labels") or []:
        if isinstance(entry, str):
            parsed.append(LabelSpec(name=entry.strip()))
        elif isinstance(entry, dict):
            for k, v in entry.items():
                if isinstance(v, dict):
                    parsed.append(
                        LabelSpec(
                            name=str(k).strip(),
                            value_type=str(v["value"]) if "value" in v else None,
                            description=str(v.get("description", "")),
                        )
                    )
                else:
                    parsed.append(LabelSpec(name=str(k).strip(), description=str(v or "")))
    return Frame(
        name=str(data.get("name") or ""),
        author=str(data.get("author") or data.get("by") or ""),
        aim=str(data.get("aim") or data.get("telos") or data.get("declared_goal") or ""),
        default_move=str(data.get("default_move") or ""),
        allowed_redirects=data.get("allowed_redirects"),
        pick=data.get("pick", "many"),
        labels=parsed,
    )


def load_frame(path: str | pathlib.Path) -> Frame:
    return parse_frame_dict(yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or {})


def load_settings(path: str | pathlib.Path) -> Settings:
    p = pathlib.Path(path).resolve()
    cfg = Settings(**(yaml.safe_load(p.read_text(encoding="utf-8")) or {}))
    updates = {}
    if cfg.frame and not pathlib.Path(cfg.frame).is_absolute():
        updates["frame"] = str((p.parent / cfg.frame).resolve())
    if cfg.store and not pathlib.Path(cfg.store).is_absolute():
        updates["store"] = str((p.parent / cfg.store).resolve())
    return cfg.model_copy(update=updates) if updates else cfg
