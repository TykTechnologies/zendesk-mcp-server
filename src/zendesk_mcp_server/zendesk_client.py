import os
import re
from datetime import datetime
from typing import Dict, Any, List

from zenpy import Zenpy
from zenpy.lib.exception import APIException
from zenpy.lib.api_objects import Comment
from zenpy.lib.api_objects import Ticket as ZenpyTicket


class ZendeskClient:
    def __init__(self, subdomain: str, email: str, token: str):
        """
        Initialize the Zendesk client using Zenpy.
        """
        self.client = Zenpy(
            subdomain=subdomain,
            email=email,
            token=token
        )

    def get_organization(self, organization_id: int) -> Dict[str, Any]:
        """
        Get organization details by ID.
        """
        try:
            org = self.client.organizations(id=organization_id)
            return {
                'id': org.id,
                'name': org.name,
                'details': getattr(org, 'details', None),
                'notes': getattr(org, 'notes', None),
                'domain_names': list(getattr(org, 'domain_names', []) or []),
                'tags': list(getattr(org, 'tags', []) or []),
                'group_id': getattr(org, 'group_id', None),
                'shared_tickets': getattr(org, 'shared_tickets', None),
                'shared_comments': getattr(org, 'shared_comments', None),
                'external_id': getattr(org, 'external_id', None),
                'created_at': str(getattr(org, 'created_at', '')),
                'updated_at': str(getattr(org, 'updated_at', '')),
            }
        except Exception as e:
            raise Exception(f"Failed to get organization {organization_id}: {str(e)}")

    def search_organizations(self, name: str, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Find organizations by name. Returns id and name only, at most `limit` matches.
        """
        # The name is placed inside a quoted name:"..." term, so strip characters that could
        # close the quote or escape it and smuggle in other search terms.
        clean = name.replace('"', ' ').replace('\\', ' ').strip()
        if not clean:
            return []
        try:
            results = self.client.search(type='organization', name=clean)
            matches = []
            for org in results:
                if len(matches) >= limit:
                    break
                matches.append({'id': org.id, 'name': org.name})
            return matches
        except Exception as e:
            raise Exception(f"Failed to search organizations: {str(e)}")

    def update_organization(self, organization_id: int, **fields: Any) -> Dict[str, Any]:
        """
        Update a Zendesk organization with provided fields.

        Supported fields: name, details, notes, domain_names, tags,
        group_id, shared_tickets, shared_comments, external_id.
        """
        try:
            org = self.client.organizations(id=organization_id)
            for key, value in fields.items():
                if value is None:
                    continue
                setattr(org, key, value)

            self.client.organizations.update(org)

            refreshed = self.client.organizations(id=organization_id)
            return {
                'id': refreshed.id,
                'name': refreshed.name,
                'details': getattr(refreshed, 'details', None),
                'notes': getattr(refreshed, 'notes', None),
                'domain_names': list(getattr(refreshed, 'domain_names', []) or []),
                'tags': list(getattr(refreshed, 'tags', []) or []),
                'group_id': getattr(refreshed, 'group_id', None),
                'shared_tickets': getattr(refreshed, 'shared_tickets', None),
                'shared_comments': getattr(refreshed, 'shared_comments', None),
                'external_id': getattr(refreshed, 'external_id', None),
                'created_at': str(getattr(refreshed, 'created_at', '')),
                'updated_at': str(getattr(refreshed, 'updated_at', '')),
            }
        except Exception as e:
            raise Exception(f"Failed to update organization {organization_id}: {str(e)}")

    def get_ticket(self, ticket_id: int) -> Dict[str, Any]:
        """
        Query a ticket by its ID
        """
        try:
            ticket = self.client.tickets(id=ticket_id)
            return {
                'id': ticket.id,
                'subject': ticket.subject,
                'description': ticket.description,
                'status': ticket.status,
                'priority': ticket.priority,
                'created_at': str(ticket.created_at),
                'updated_at': str(ticket.updated_at),
                'requester_id': ticket.requester_id,
                'assignee_id': ticket.assignee_id,
                'organization_id': ticket.organization_id,
                'custom_fields': ticket.custom_fields,
            }
        except Exception as e:
            raise Exception(f"Failed to get ticket {ticket_id}: {str(e)}")

    def get_ticket_comments(self, ticket_id: int) -> List[Dict[str, Any]]:
        """
        Get all comments for a specific ticket.
        """
        try:
            comments = self.client.tickets.comments(ticket=ticket_id)
            return [{
                'id': comment.id,
                'author_id': comment.author_id,
                'body': comment.body,
                'html_body': comment.html_body,
                'public': comment.public,
                'created_at': str(comment.created_at)
            } for comment in comments]
        except Exception as e:
            raise Exception(f"Failed to get comments for ticket {ticket_id}: {str(e)}")

    def post_comment(self, ticket_id: int, comment: str, public: bool = True) -> str:
        """
        Post a comment to an existing ticket.
        """
        try:
            ticket = self.client.tickets(id=ticket_id)
            ticket.comment = Comment(
                html_body=comment,
                public=public
            )
            self.client.tickets.update(ticket)
            return comment
        except Exception as e:
            raise Exception(f"Failed to post comment on ticket {ticket_id}: {str(e)}")

    def add_internal_note(self, ticket_id: int, note: str, release_version: str, jira_keys: List[str]) -> str:
        """
        Add a private note holding a release-watch draft. There is deliberately no way to make it
        public. Pilot: only tickets tagged release-watch-pilot are accepted. An on-hold ticket is
        set to open in the same update. jira_keys are the fixed bugs the note covers: a ticket whose
        earlier notes cover even part of the draft is refused, whatever the release.
        """
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", release_version):
            return "Refused: release_version must be number.number.number. Nothing was posted."
        if not jira_keys or not all(re.fullmatch(r"TT-[0-9]+", key) for key in jira_keys):
            return "Refused: jira_keys must list the TT keys this note covers. Nothing was posted."
        if not note.strip():
            return "Refused: the note is empty. Nothing was posted."
        try:
            # Zenpy caches tickets; the tag and status checks must see the current ticket.
            self.client.purge_cache("ticket")
            ticket = self.client.tickets(id=ticket_id)
            if "release-watch-pilot" not in (ticket.tags or []):
                return f"Refused: #{ticket_id} has no release-watch-pilot tag. Nothing was posted."
            if ticket.status not in ("new", "open", "pending", "hold"):
                return f"Refused: #{ticket_id} is {ticket.status}. Nothing was posted."
            if not ticket.updated_at:
                return f"Refused: cannot check for concurrent changes on #{ticket_id}."
            # Use the same Jira Issues field as the release-watch lookup. A search
            # result or a TT key mentioned in the subject is not a ticket link.
            linked = {
                key.strip()
                for field in ticket.custom_fields or []
                if str(field.get("id")) == "360015511059"
                for key in str(field.get("value") or "").split(",")
            }
            requested = set(jira_keys)
            if requested != set(re.findall(r"\bTT-[0-9]+\b", note)) or not requested <= linked:
                return f"Refused: draft keys must match jira_keys and be linked to #{ticket_id}."
            covered = set()
            for existing in self.client.tickets.comments(ticket=ticket_id):
                header = re.match(r"\s*\[release-watch ([0-9.]+)([^\]]*)\]", existing.body or "")
                if existing.public or not header:
                    continue
                keys = re.findall(r"TT-[0-9]+", header.group(2))
                # The first notes had no keys in their header, only the version.
                if not keys and header.group(1) == release_version:
                    return f"Refused: already posted on #{ticket_id} for {release_version}. Nothing was posted."
                covered.update(keys)
            overlap = requested & covered
            if overlap:
                return (f"Refused: already posted on #{ticket_id} for {', '.join(sorted(overlap))}. "
                        "Nothing was posted. Review a fresh draft for any remaining fixes.")
            reopen = {"status": "open"} if ticket.status == "hold" else {}
            # Require the exact ticket revision checked above, including its tag and status.
            self.client.tickets.update(ZenpyTicket(
                id=ticket_id,
                safe_update=True,
                updated_stamp=ticket.updated_at,
                comment=Comment(
                    body=f"[release-watch {release_version}: {', '.join(jira_keys)}] "
                         f"Draft reply, review before sending:\n\n{note.strip()}",
                    public=False,
                ),
                **reopen,
            ))
            moved = " Status changed from on-hold to open." if reopen else ""
            return f"Internal note posted on #{ticket_id}.{moved}"
        except APIException as exc:
            if getattr(exc.response, "status_code", None) == 409:
                return f"Refused: #{ticket_id} changed during review. Refresh the draft. Nothing was posted."
            raise

    def search_tickets(
        self,
        query: str | None = None,
        status: str | None = None,
        priority: str | None = None,
        assignee: int | None = None,
        requester: int | None = None,
        commenter: int | None = None,
        group: int | None = None,
        organization: int | None = None,
        tags: List[str] | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        updated_after: datetime | None = None,
        updated_before: datetime | None = None,
        sort_by: str = 'created_at',
        sort_order: str = 'desc',
        page: int = 1,
        per_page: int = 25,
    ) -> Dict[str, Any]:
        """
        Search tickets using Zenpy with various filters.

        Args:
            query: Free text search query
            status: Filter by status (new, open, pending, hold, solved, closed)
            priority: Filter by priority (low, normal, high, urgent)
            assignee: Filter by assignee user ID
            requester: Filter by requester user ID
            commenter: Filter by commenter user ID
            group: Filter by group ID
            organization: Filter by organization ID
            tags: Filter by tags (list of tag strings)
            created_after: Tickets created after this datetime
            created_before: Tickets created before this datetime
            updated_after: Tickets updated after this datetime
            updated_before: Tickets updated before this datetime
            sort_by: Field to sort by (created_at, updated_at, priority, status)
            sort_order: Sort order (asc or desc)
            page: Page number (1-based)
            per_page: Number of tickets per page (max 100)

        Returns:
            Dict containing tickets and pagination info
        """
        try:
            per_page = min(per_page, 100)

            # Build search kwargs
            search_kwargs: Dict[str, Any] = {
                'type': 'ticket',
                'sort_by': sort_by,
                'sort_order': sort_order,
            }

            if status:
                search_kwargs['status'] = status
            if priority:
                search_kwargs['priority'] = priority
            if assignee:
                search_kwargs['assignee'] = assignee
            if requester:
                search_kwargs['requester'] = requester
            if commenter:
                search_kwargs['commenter'] = commenter
            if group:
                search_kwargs['group'] = group
            if organization:
                search_kwargs['organization'] = organization
            if tags:
                search_kwargs['tags'] = tags
            if created_after:
                search_kwargs['created_after'] = created_after
            if created_before:
                search_kwargs['created_before'] = created_before
            if updated_after:
                search_kwargs['updated_after'] = updated_after
            if updated_before:
                search_kwargs['updated_before'] = updated_before

            # Execute search with optional query
            if query:
                results = self.client.search(query, **search_kwargs)
            else:
                results = self.client.search(**search_kwargs)

            # Paginate through results
            skip = (page - 1) * per_page
            ticket_list = []
            skipped = 0
            collected = 0

            for ticket in results:
                if skipped < skip:
                    skipped += 1
                    continue
                if collected >= per_page:
                    has_more = True
                    break
                ticket_list.append({
                    'id': ticket.id,
                    'subject': ticket.subject,
                    'status': ticket.status,
                    'priority': ticket.priority,
                    'description': ticket.description,
                    'created_at': str(ticket.created_at),
                    'updated_at': str(ticket.updated_at),
                    'requester_id': ticket.requester_id,
                    'assignee_id': ticket.assignee_id,
                    'organization_id': ticket.organization_id,
                    'custom_fields': ticket.custom_fields,
                })
                collected += 1
            else:
                has_more = False

            return {
                'tickets': ticket_list,
                'page': page,
                'per_page': per_page,
                'count': len(ticket_list),
                'has_more': has_more,
                'next_page': page + 1 if has_more else None,
            }
        except Exception as e:
            raise Exception(f"Failed to search tickets: {str(e)}")

    def get_all_articles(self) -> Dict[str, Any]:
        """
        Fetch help center articles as knowledge base.
        Returns a Dict of section -> [article].
        """
        try:
            # Get all sections
            sections = self.client.help_center.sections()

            # Get articles for each section
            kb = {}
            for section in sections:
                articles = self.client.help_center.sections.articles(section.id)
                kb[section.name] = {
                    'section_id': section.id,
                    'description': section.description,
                    'articles': [{
                        'id': article.id,
                        'title': article.title,
                        'body': article.body,
                        'updated_at': str(article.updated_at),
                        'url': article.html_url
                    } for article in articles]
                }

            return kb
        except Exception as e:
            raise Exception(f"Failed to fetch knowledge base: {str(e)}")

    def create_ticket(
        self,
        subject: str,
        description: str,
        requester_id: int | None = None,
        assignee_id: int | None = None,
        priority: str | None = None,
        type: str | None = None,
        tags: List[str] | None = None,
        custom_fields: List[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        """
        Create a new Zendesk ticket using Zenpy and return essential fields.

        Args:
            subject: Ticket subject
            description: Ticket description (plain text). Will also be used as initial comment.
            requester_id: Optional requester user ID
            assignee_id: Optional assignee user ID
            priority: Optional priority (low, normal, high, urgent)
            type: Optional ticket type (problem, incident, question, task)
            tags: Optional list of tags
            custom_fields: Optional list of dicts: {id: int, value: Any}
        """
        try:
            ticket = ZenpyTicket(
                subject=subject,
                description=description,
                requester_id=requester_id,
                assignee_id=assignee_id,
                priority=priority,
                type=type,
                tags=tags,
                custom_fields=custom_fields,
            )
            created_audit = self.client.tickets.create(ticket)
            # Fetch created ticket id from audit
            created_ticket_id = getattr(getattr(created_audit, 'ticket', None), 'id', None)
            if created_ticket_id is None:
                # Fallback: try to read id from audit events
                created_ticket_id = getattr(created_audit, 'id', None)

            # Fetch full ticket to return consistent data
            created = self.client.tickets(id=created_ticket_id) if created_ticket_id else None

            return {
                'id': getattr(created, 'id', created_ticket_id),
                'subject': getattr(created, 'subject', subject),
                'description': getattr(created, 'description', description),
                'status': getattr(created, 'status', 'new'),
                'priority': getattr(created, 'priority', priority),
                'type': getattr(created, 'type', type),
                'created_at': str(getattr(created, 'created_at', '')),
                'updated_at': str(getattr(created, 'updated_at', '')),
                'requester_id': getattr(created, 'requester_id', requester_id),
                'assignee_id': getattr(created, 'assignee_id', assignee_id),
                'organization_id': getattr(created, 'organization_id', None),
                'tags': list(getattr(created, 'tags', tags or []) or []),
            }
        except Exception as e:
            raise Exception(f"Failed to create ticket: {str(e)}")

    def update_ticket(self, ticket_id: int, **fields: Any) -> Dict[str, Any]:
        """
        Update a Zendesk ticket with provided fields using Zenpy.

        Supported fields include common ticket attributes like:
        subject, status, priority, type, assignee_id, requester_id,
        tags (list[str]), custom_fields (list[dict]), due_at, etc.
        """
        try:
            # Load the ticket, mutate fields directly, and update
            ticket = self.client.tickets(id=ticket_id)
            for key, value in fields.items():
                if value is None:
                    continue
                setattr(ticket, key, value)

            # This call returns a TicketAudit (not a Ticket). Don't read attrs from it.
            self.client.tickets.update(ticket)

            # Fetch the fresh ticket to return consistent data
            refreshed = self.client.tickets(id=ticket_id)

            return {
                'id': refreshed.id,
                'subject': refreshed.subject,
                'description': refreshed.description,
                'status': refreshed.status,
                'priority': refreshed.priority,
                'type': getattr(refreshed, 'type', None),
                'created_at': str(refreshed.created_at),
                'updated_at': str(refreshed.updated_at),
                'requester_id': refreshed.requester_id,
                'assignee_id': refreshed.assignee_id,
                'organization_id': refreshed.organization_id,
                'tags': list(getattr(refreshed, 'tags', []) or []),
            }
        except Exception as e:
            raise Exception(f"Failed to update ticket {ticket_id}: {str(e)}")