"""Provides the objects for the audit service."""

import datetime
import uuid
from collections.abc import Callable
from typing import Annotated, Any, ClassVar, Generic, NewType, TypeVar, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fastapi_factory_utilities.core.plugins.aiopika_plugin.types import PartStr
from fastapi_factory_utilities.core.utils.api import ApiField, ApiResponseModelAbstract, SearchableEntity, redact

EntityName = NewType("EntityName", PartStr)
UseCaseName = NewType("UseCaseName", PartStr)
EntityFunctionalEventName = NewType("EntityFunctionalEventName", PartStr)
ServiceName = NewType("ServiceName", PartStr)
DomainName = NewType("DomainName", PartStr)

GenericPersistedEntityId = TypeVar("GenericPersistedEntityId", bound=uuid.UUID)


class AuditableEntity(
    SearchableEntity,
    ApiResponseModelAbstract,
    BaseModel,
    Generic[GenericPersistedEntityId],
):
    """Auditable entity that does not assume ODM persistence metadata.

    Subclass :class:`PersistedAuditableEntity` when the actor is a stored document
    (revision id and optional auto-generated id, matching :class:`PersistedEntity`).
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="allow", arbitrary_types_allowed=True)

    id: Annotated[GenericPersistedEntityId, ApiField(searchable=True)]
    created_at: Annotated[datetime.datetime, ApiField(searchable=True)]
    updated_at: Annotated[datetime.datetime, ApiField(searchable=True)]
    deleted_at: Annotated[datetime.datetime | None, ApiField(searchable=True)] = None
    published: Annotated[bool, ApiField(searchable=True)] = False
    published_at: Annotated[datetime.datetime | None, ApiField(searchable=True)] = None


class PersistedAuditableEntity(AuditableEntity[GenericPersistedEntityId], Generic[GenericPersistedEntityId]):
    """Auditable entity with persistence fields aligned to ``PersistedEntity``."""

    id: Annotated[GenericPersistedEntityId, ApiField(searchable=True)] = Field(
        default_factory=cast(Callable[[], GenericPersistedEntityId], uuid.uuid4)
    )
    revision_id: uuid.UUID | None = Field(default=None)
    # Mirrored on BaseDocument / PersistedEntity. Not searchable / not an API field.
    schema_version: int = Field(default=0)


AuditEventActorGeneric = TypeVar("AuditEventActorGeneric", bound=AuditableEntity[Any])


class AuditEventObject(SearchableEntity, ApiResponseModelAbstract, BaseModel, Generic[AuditEventActorGeneric]):
    """Audit event object.

    Attributes:
        id: The ID of the entity that triggered the event if has one (optional).
        what: The name of the entity.
        why: The name of the functional event.
        where: The name of the service.
        when: The date and time of the event.
        who: The dictionary of ids of the actors involved in the event.
        (always at least contains the id of the actor who performed the event but can contains more ids id needed like
        segmentation ids (realms, groups, etc.))
    """

    id: Annotated[uuid.UUID | None, ApiField(searchable=True)] = None
    what: Annotated[EntityName, ApiField(searchable=True)]
    why: Annotated[EntityFunctionalEventName, ApiField(searchable=True)]
    where: Annotated[ServiceName, ApiField(searchable=True)]
    when: Annotated[datetime.datetime, ApiField(searchable=True)]
    who: Annotated[dict[str, Any], ApiField(searchable=True)]
    entity: Annotated[AuditEventActorGeneric, ApiField(searchable=True)]
    domain: Annotated[DomainName, ApiField(searchable=True)]
    service: Annotated[ServiceName, ApiField(searchable=True)]
    use_case: Annotated[UseCaseName, ApiField(searchable=True)] = Field(default=UseCaseName(PartStr("unknown")))
    metadata: Annotated[dict[str, Any], ApiField(searchable=True)] = Field(default_factory=dict)

    @field_validator("who")
    @classmethod
    def who_validator(cls, value: Any) -> dict[str, Any]:
        """Validate the who."""
        # Check if the value is a dictionary
        if not isinstance(value, dict):
            raise ValueError("Who must be a dictionary.")
        value_dict: dict[str, Any] = cast(dict[str, Any], value)
        # Check if the dictionary is empty
        if len(value_dict) == 0:
            raise ValueError("Who must not be empty.")
        return value_dict

    @classmethod
    def pre_publish_hook(cls, entity: AuditEventActorGeneric) -> AuditEventActorGeneric:
        """Redact :class:`~fastapi_factory_utilities.core.utils.api.Redacted` fields and drop undeclared extras.

        Default implementation runs :func:`~fastapi_factory_utilities.core.utils.api.redact`
        so services can mark sensitive fields declaratively. Undeclared extra fields
        (``extra="allow"``) cannot carry ``Redacted`` markers, so they are never published. Override to add
        custom filtering; call ``super().pre_publish_hook(entity)`` first when
        you still want marker-based redaction.

        Args:
            entity: The entity to filter.

        Returns:
            The filtered entity.
        """
        redacted: AuditEventActorGeneric = redact(entity)
        if getattr(redacted, "__pydantic_extra__", None):
            redacted = redacted.model_copy()
            redacted.__pydantic_extra__ = {}
        return redacted
