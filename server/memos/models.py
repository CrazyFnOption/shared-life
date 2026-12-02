"""Wire validation for memo-specific versioned mutations."""
from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, model_serializer


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Operation(Model):
    op_id: UUID
    entity_type: Literal['category', 'memo', 'focus', 'category_order', 'deletion_request']
    entity_id: UUID
    kind: str = Field(min_length=1, max_length=40)
    base_version: int = Field(ge=0, le=9223372036854775806, strict=True)
    data: dict


class Attachment(Model):
    id: UUID
    kind: Literal['photo', 'file']
    name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=150, pattern=r'^[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+$')
    size_bytes: int = Field(ge=0, le=20*1024*1024, strict=True)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')

    @field_validator('name', mode='before')
    @classmethod
    def filename(cls, value):
        if isinstance(value,str):
            value=value.strip()
            if any(ord(c)<32 for c in value):
                raise ValueError('Invalid filename')
        return value


class ChecklistItem(Model):
    id: UUID
    text: str = Field(min_length=1,max_length=500)

    @field_validator('text',mode='before')
    @classmethod
    def trim_text(cls,value):
        return value.strip() if isinstance(value,str) else value


class ChecklistCheck(Model):
    item_id: UUID
    checked: bool = Field(strict=True)


class NudgeData(Model):
    base_version: int = Field(ge=1, strict=True)
    occurrence_at: datetime

    @field_validator('occurrence_at')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None: raise ValueError('Timezone required')
        return value


class MemoData(Model):
    rotation_first_id: UUID | None = None
    checklist_items: list[ChecklistItem] | None = Field(default=None,max_length=100)
    checklist_checks: list[ChecklistCheck] | None = Field(default=None,max_length=100)
    checklist_occurrence_at: datetime | None = None

    @field_validator('checklist_occurrence_at')
    @classmethod
    def checked_occurrence(cls,value):
        if value is not None and value.tzinfo is None:raise ValueError('Timezone required')
        return value
    category_id: UUID | None = None
    kind: Literal['memo','schedule'] = 'memo'
    schedule: 'Schedule | None' = None
    reminders: list['Reminder'] = Field(default_factory=list,max_length=20)
    recurrence: 'Recurrence | None' = None
    title: str = Field(min_length=1,max_length=200)
    body_markdown: str = ''
    attachments: list[Attachment] = Field(default_factory=list,max_length=100)

    @field_validator('title', mode='before')
    @classmethod
    def trim_title(cls,value):
        return value.strip() if isinstance(value,str) else value

    @field_validator('body_markdown')
    @classmethod
    def body_limit(cls,value):
        if len(value.encode('utf-8'))>200*1024:
            raise ValueError('Body exceeds 200 KiB')
        return value


class CategoryData(Model):
    name: str = Field(min_length=1,max_length=40)

    @field_validator('name',mode='before')
    @classmethod
    def trim_name(cls,value):
        return value.strip() if isinstance(value,str) else value


class CompleteData(Model):
    message_id: str | None = None
    completed: bool = Field(strict=True)
    occurrence_date: date | None = None
    occurrence_at: datetime | None = None

    @model_validator(mode='after')
    def target(self):
        if self.occurrence_at is not None and (self.occurrence_at.tzinfo is None or self.occurrence_date is not None):raise ValueError('Expected one timezone-aware occurrence')
        return self


class Schedule(Model):
    start_date: date
    end_date: date | None = None
    start_time: str | None = Field(default=None,pattern=r'^(?:[01][0-9]|2[0-3]):(?:00|30)$')
    end_time: str | None = Field(default=None,pattern=r'^(?:[01][0-9]|2[0-3]):(?:00|30)$')

    @model_validator(mode='after')
    def interval(self):
        if not 1901<=self.start_date.year<=2099 or self.end_date and not 1901<=self.end_date.year<=2099:raise ValueError('Supported schedule years are 1901..2099')
        if self.start_time is None and self.end_time is not None:raise ValueError('All-day cannot have an end time')
        if self.start_time is not None and self.end_date is not None and self.end_time is None:raise ValueError('Timed end needs a time')
        if self.end_time is not None and self.end_date is None:self.end_date=self.start_date
        if self.end_date and (self.end_date<self.start_date or self.end_time and (self.end_date,self.end_time)<=(self.start_date,self.start_time)):raise ValueError('Invalid end')
        return self


class Reminder(Model):
    id: UUID
    mode: Literal['absolute','relative'] = 'absolute'
    at: datetime | None = None
    offset_minutes: int = Field(default=0,ge=0,le=525600,strict=True)
    recipient_ids: list[UUID] = Field(default_factory=list,max_length=100)
    all_members: bool = Field(default=False,strict=True)

    @model_validator(mode='after')
    def rule(self):
        if self.mode=='absolute' and self.at is None or self.mode=='relative' and self.at is not None:raise ValueError('Invalid reminder time')
        if len(set(self.recipient_ids))!=len(self.recipient_ids):raise ValueError('Duplicate recipient')
        return self


class Recurrence(Model):
    frequency: Literal['daily','weekly','monthly','yearly']
    interval: int = Field(default=1,ge=1,le=99,strict=True)
    calendar: Literal['solar','lunar'] = 'solar'
    start_date: date
    until: date | None = None
    lunar_month: int | None = Field(default=None,ge=1,le=12,strict=True)
    lunar_day: int | None = Field(default=None,ge=1,le=30,strict=True)
    lunar_leap: bool = False
    weekdays: list[int] | None = Field(default=None,min_length=1,max_length=7)
    month_days: list[int] | None = Field(default=None,min_length=1,max_length=31)

    @field_validator('weekdays','month_days',mode='before')
    @classmethod
    def selected_days(cls,value,info):
        if value is None:return value
        maximum=7 if info.field_name=='weekdays' else 31
        if not isinstance(value,list) or any(type(day)!=int or not 1<=day<=maximum for day in value) or len(set(value))!=len(value):raise ValueError('Invalid selected days')
        return sorted(value)

    @model_serializer(mode='wrap')
    def keep_legacy_shape(self,handler):
        data=handler(self)
        for key in ('weekdays','month_days'):
            if getattr(self,key) is None:data.pop(key,None)
        return data

    @model_validator(mode='after')
    def valid(self):
        if self.weekdays is not None and self.frequency!='weekly' or self.month_days is not None and self.frequency!='monthly':raise ValueError('Selected days require matching frequency')
        if self.until and self.until<self.start_date:raise ValueError('Invalid recurrence end')
        if self.calendar=='lunar' and (self.frequency!='yearly' or self.lunar_month is None or self.lunar_day is None):raise ValueError('Lunar requires yearly month and day')
        if not 1901<=self.start_date.year<=2099 or self.until and self.until.year>2099:raise ValueError('Supported recurrence years are 1901..2099')
        return self


class ArchiveData(Model):
    archived: bool = Field(strict=True)
    occurrence_date: date | None = None
    occurrence_at: datetime | None = None

    @model_validator(mode='after')
    def target(self):
        if self.occurrence_at is not None and (self.occurrence_at.tzinfo is None or self.occurrence_date is not None):raise ValueError('Expected one timezone-aware occurrence')
        return self


class Empty(Model):
    pass


class CategoryDelete(Model):
    target_category_id: UUID | None = None


class FocusTarget(Model):
    kind: Literal['memo','plan_task']
    id: UUID


class FocusData(Model):
    targets: list[FocusTarget] = Field(max_length=1000)


class CategoryOrderData(Model):
    category_ids: list[UUID] = Field(max_length=1000)


class DeletionData(Model):
    memo_id: UUID
    target_version: int = Field(ge=1,strict=True)
    reason: str = Field(default='',max_length=2000)


class DecideData(Model):
    accepted: bool = Field(strict=True)


MemoData.model_rebuild()


class ArchiveOccurrenceState(Model):
    archived_at: datetime | None = None
    completed: bool = Field(strict=True)
    suppressed: bool = Field(default=False,strict=True)
    schedule: Schedule | None = None


class ArchiveState(Model):
    archived_at: datetime | None = None
    reason: Literal['complete','archive','expired'] | None = None
    suppressed: bool = Field(default=False,strict=True)
    occurrences: dict[date,ArchiveOccurrenceState] = Field(default_factory=dict)
    reminder_occurrences: dict[datetime,'ReminderOccurrenceState'] = Field(default_factory=dict)

    @model_validator(mode='after')
    def aware_occurrences(self):
        if any(at.tzinfo is None for at in self.reminder_occurrences):raise ValueError('Occurrence keys require timezone')
        return self


class ReminderOccurrenceState(Model):
    reminder_id: UUID
    archived_at: datetime | None = None
    completed: bool = Field(strict=True)


ArchiveState.model_rebuild()


class CheckItemData(Model):
    item_id: UUID
    checked: bool = Field(strict=True)
    occurrence_at: datetime | None = None

    @field_validator('occurrence_at')
    @classmethod
    def aware(cls,value):
        if value is not None and value.tzinfo is None:raise ValueError('Timezone required')
        return value


class SnoozeData(Model):
    message_id: str
    occurrence_at: datetime
    until: datetime

    @model_validator(mode='after')
    def aware(self):
        if self.occurrence_at.tzinfo is None or self.until.tzinfo is None:raise ValueError('Timezone required')
        return self


class ChecklistEntry(Model):
    checked_ids: list[UUID] = Field(default_factory=list,max_length=100)
    items_snapshot: list[ChecklistItem] | None = Field(default=None,max_length=100)


class Checklist(Model):
    items: list[ChecklistItem] = Field(max_length=100)
    states: dict[str,ChecklistEntry]

    @model_validator(mode='after')
    def valid(self):
        if len({item.id for item in self.items})!=len(self.items):raise ValueError('Duplicate item')
        for key,entry in self.states.items():
            if key!='whole':
                instant=datetime.fromisoformat(key)
                if instant.tzinfo is None:raise ValueError('Timezone required')
            items=entry.items_snapshot if entry.items_snapshot is not None else self.items
            if len({item.id for item in items})!=len(items) or len(set(entry.checked_ids))!=len(entry.checked_ids) or not set(entry.checked_ids)<={item.id for item in items}:raise ValueError('Invalid checked IDs')
        return self
