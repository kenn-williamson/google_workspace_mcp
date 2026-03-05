"""
Google Workspace Directory MCP Tools

This module provides two sets of directory tools:

1. **People API tools** (search_directory_people, get_directory_person, list_directory_people)
   - Work for all Google Workspace users via the People API directory.readonly scope.

2. **Admin SDK tools** (admin_search_directory_users, admin_get_directory_user, etc.)
   - Require Google Workspace admin privileges via the Admin SDK Directory API.
"""

import asyncio
import logging
from typing import Any, Dict, Optional

from mcp import Resource

from auth.service_decorator import require_google_service
from core.server import server
from core.utils import handle_http_errors

logger = logging.getLogger(__name__)

# Default readMask for People API directory queries
_DIRECTORY_READ_MASK = "names,emailAddresses,phoneNumbers,organizations,photos"


# --- Formatters ---


def _format_directory_person(person: Dict[str, Any]) -> str:
    """
    Format a People API Person resource (from directory) into a readable string.

    Args:
        person: The Person resource from the People API.

    Returns:
        Formatted string representation of the directory person.
    """
    lines = []

    # Names
    names = person.get("names", [])
    if names:
        display_name = names[0].get("displayName", "")
        if display_name:
            lines.append(f"Name: {display_name}")

    # Email addresses
    emails = person.get("emailAddresses", [])
    if emails:
        email_list = [e.get("value", "") for e in emails if e.get("value")]
        if email_list:
            lines.append(f"Email: {', '.join(email_list)}")

    # Phone numbers
    phones = person.get("phoneNumbers", [])
    if phones:
        phone_list = [p.get("value", "") for p in phones if p.get("value")]
        if phone_list:
            lines.append(f"Phone: {', '.join(phone_list)}")

    # Organizations
    orgs = person.get("organizations", [])
    if orgs:
        org = orgs[0]
        org_parts = []
        if org.get("title"):
            org_parts.append(org["title"])
        if org.get("name"):
            org_parts.append(f"at {org['name']}")
        if org.get("department"):
            org_parts.append(f"({org['department']})")
        if org_parts:
            lines.append(f"Organization: {' '.join(org_parts)}")

    # Photos
    photos = person.get("photos", [])
    if photos:
        url = photos[0].get("url", "")
        if url:
            lines.append(f"Photo: {url}")

    if not lines:
        resource_name = person.get("resourceName", "Unknown")
        lines.append(f"Person: {resource_name} (no details available)")

    return "\n".join(lines)


def _format_directory_user(user: Dict[str, Any]) -> str:
    """
    Format a Directory API User resource into a readable string.

    Args:
        user: The User resource from the Directory API.

    Returns:
        Formatted string representation of the user.
    """
    lines = []

    primary_email = user.get("primaryEmail", "Unknown")
    lines.append(f"Email: {primary_email}")

    name = user.get("name", {})
    full_name = name.get("fullName") or name.get("displayName", "")
    if full_name:
        lines.append(f"Name: {full_name}")

    if user.get("orgUnitPath"):
        lines.append(f"Org Unit: {user['orgUnitPath']}")

    if user.get("isAdmin"):
        lines.append("Admin: Yes")

    if user.get("suspended"):
        lines.append("Suspended: Yes")

    if user.get("lastLoginTime"):
        lines.append(f"Last Login: {user['lastLoginTime']}")

    if user.get("creationTime"):
        lines.append(f"Created: {user['creationTime']}")

    # Organizations (job title, department, etc.)
    orgs = user.get("organizations", [])
    if orgs:
        org = orgs[0]
        if org.get("title"):
            lines.append(f"Title: {org['title']}")
        if org.get("department"):
            lines.append(f"Department: {org['department']}")

    # Phone numbers
    phones = user.get("phones", [])
    if phones:
        phone_list = [p.get("value", "") for p in phones if p.get("value")]
        if phone_list:
            lines.append(f"Phone: {', '.join(phone_list)}")

    # Aliases
    aliases = user.get("aliases", [])
    if aliases:
        lines.append(f"Aliases: {', '.join(aliases)}")

    if user.get("thumbnailPhotoUrl"):
        lines.append(f"Photo: {user['thumbnailPhotoUrl']}")

    return "\n".join(lines)


def _format_directory_group(group: Dict[str, Any]) -> str:
    """
    Format a Directory API Group resource into a readable string.

    Args:
        group: The Group resource from the Directory API.

    Returns:
        Formatted string representation of the group.
    """
    lines = []

    lines.append(f"Email: {group.get('email', 'Unknown')}")

    if group.get("name"):
        lines.append(f"Name: {group['name']}")

    if group.get("description"):
        desc = group["description"]
        if len(desc) > 200:
            desc = desc[:200] + "..."
        lines.append(f"Description: {desc}")

    if group.get("directMembersCount"):
        lines.append(f"Members: {group['directMembersCount']}")

    if group.get("aliases"):
        lines.append(f"Aliases: {', '.join(group['aliases'])}")

    if group.get("adminCreated") is not None:
        lines.append(f"Admin Created: {'Yes' if group['adminCreated'] else 'No'}")

    return "\n".join(lines)


def _format_group_member(member: Dict[str, Any]) -> str:
    """
    Format a Directory API Member resource into a readable string.

    Args:
        member: The Member resource from the Directory API.

    Returns:
        Formatted string representation of the group member.
    """
    lines = []

    lines.append(f"Email: {member.get('email', 'Unknown')}")

    if member.get("role"):
        lines.append(f"Role: {member['role']}")

    if member.get("type"):
        lines.append(f"Type: {member['type']}")

    if member.get("status"):
        lines.append(f"Status: {member['status']}")

    return "\n".join(lines)


# --- People API Tools (work for all users) ---


@server.tool()
@require_google_service("people", "directory_read")
@handle_http_errors("search_directory_people", service_type="people")
async def search_directory_people(
    service: Resource,
    user_google_email: str,
    query: str,
    page_size: int = 100,
    page_token: Optional[str] = None,
) -> str:
    """Search for people in your Google Workspace domain directory.

    Uses the People API to search domain profiles by name or email prefix.
    Works for all users (no admin privileges required).

    Args:
        user_google_email (str): The user's Google email address. Required.
        query (str): Search query. Prefix-matches on name or email address.
            Example: "John" or "john@".
        page_size (int): Number of results to return (1-1000). Default 100.
        page_token (str): Token for pagination from a previous response.

    Returns:
        Formatted list of directory people matching the query.
    """
    page_size = max(1, min(1000, page_size))

    kwargs = {
        "query": query,
        "sources": ["DIRECTORY_SOURCE_TYPE_DOMAIN_PROFILE"],
        "readMask": _DIRECTORY_READ_MASK,
        "pageSize": page_size,
    }

    if page_token:
        kwargs["pageToken"] = page_token

    results = await asyncio.to_thread(
        lambda: service.people().searchDirectoryPeople(**kwargs).execute()
    )

    people = results.get("people", [])
    if not people:
        return f"No people found matching '{query}'."

    formatted = [_format_directory_person(p) for p in people]
    output = f"Found {len(people)} person(s):\n\n" + "\n---\n".join(formatted)

    next_page_token = results.get("nextPageToken")
    if next_page_token:
        output += f"\n\n[More results available. Use page_token: {next_page_token}]"

    return output


@server.tool()
@require_google_service("people", "directory_read")
@handle_http_errors("get_directory_person", service_type="people")
async def get_directory_person(
    service: Resource,
    user_google_email: str,
    user_key: str,
) -> str:
    """Get details for a specific person in your Google Workspace domain directory.

    Searches the directory for an exact match on the given email or name and
    returns the first result. Works for all users (no admin privileges required).

    Args:
        user_google_email (str): The user's Google email address. Required.
        user_key (str): The email address or name of the person to look up.

    Returns:
        Formatted details of the directory person.
    """
    results = await asyncio.to_thread(
        lambda: service.people()
        .searchDirectoryPeople(
            query=user_key,
            sources=["DIRECTORY_SOURCE_TYPE_DOMAIN_PROFILE"],
            readMask=_DIRECTORY_READ_MASK,
            pageSize=10,
        )
        .execute()
    )

    people = results.get("people", [])
    if not people:
        return f"No person found matching '{user_key}'."

    # Try to find an exact email match first
    for person in people:
        emails = person.get("emailAddresses", [])
        for email in emails:
            if email.get("value", "").lower() == user_key.lower():
                return _format_directory_person(person)

    # Fall back to first result
    return _format_directory_person(people[0])


@server.tool()
@require_google_service("people", "directory_read")
@handle_http_errors("list_directory_people", service_type="people")
async def list_directory_people(
    service: Resource,
    user_google_email: str,
    page_size: int = 100,
    page_token: Optional[str] = None,
) -> str:
    """List people in your Google Workspace domain directory.

    Uses the People API to browse all domain profiles.
    Works for all users (no admin privileges required).

    Args:
        user_google_email (str): The user's Google email address. Required.
        page_size (int): Number of results to return (1-1000). Default 100.
        page_token (str): Token for pagination from a previous response.

    Returns:
        Formatted list of directory people.
    """
    page_size = max(1, min(1000, page_size))

    kwargs = {
        "sources": ["DIRECTORY_SOURCE_TYPE_DOMAIN_PROFILE"],
        "readMask": _DIRECTORY_READ_MASK,
        "pageSize": page_size,
    }

    if page_token:
        kwargs["pageToken"] = page_token

    results = await asyncio.to_thread(
        lambda: service.people().listDirectoryPeople(**kwargs).execute()
    )

    people = results.get("people", [])
    if not people:
        return "No people found in the domain directory."

    formatted = [_format_directory_person(p) for p in people]
    output = f"Found {len(people)} person(s):\n\n" + "\n---\n".join(formatted)

    next_page_token = results.get("nextPageToken")
    if next_page_token:
        output += f"\n\n[More results available. Use page_token: {next_page_token}]"

    return output


# --- Admin SDK Tools (require admin privileges) ---


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_search_directory_users", service_type="admin")
async def admin_search_directory_users(
    service: Resource,
    user_google_email: str,
    query: Optional[str] = None,
    max_results: int = 100,
    page_token: Optional[str] = None,
) -> str:
    """Search or list users in your Google Workspace domain directory. Requires admin privileges.

    Uses the Admin SDK Directory API with domain-public view.

    Args:
        user_google_email (str): The user's Google email address. Required.
        query (str): Optional search query. Supports fields like name, email,
            orgName, orgTitle, orgDepartment. Example: "name:John" or "orgDepartment:Engineering".
            If not provided, lists all users.
        max_results (int): Maximum number of results to return (1-500). Default 100.
        page_token (str): Token for pagination. Use the value from a previous response to get the next page.

    Returns:
        Formatted list of directory users matching the query.
    """
    max_results = max(1, min(500, max_results))

    kwargs = {
        "customer": "my_customer",
        "viewType": "domain_public",
        "maxResults": max_results,
        "orderBy": "email",
    }

    if query:
        kwargs["query"] = query
    if page_token:
        kwargs["pageToken"] = page_token

    results = await asyncio.to_thread(
        lambda: service.users().list(**kwargs).execute()
    )

    users = results.get("users", [])
    if not users:
        return "No users found matching your query."

    formatted_users = []
    for user in users:
        formatted_users.append(_format_directory_user(user))

    output = f"Found {len(users)} user(s):\n\n" + "\n---\n".join(formatted_users)

    next_page_token = results.get("nextPageToken")
    if next_page_token:
        output += f"\n\n[More results available. Use page_token: {next_page_token}]"

    return output


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_get_directory_user", service_type="admin")
async def admin_get_directory_user(
    service: Resource,
    user_google_email: str,
    user_key: str,
) -> str:
    """Get details for a specific user in the Google Workspace domain directory. Requires admin privileges.

    Uses the Admin SDK Directory API with domain-public view.

    Args:
        user_google_email (str): The user's Google email address. Required.
        user_key (str): The email address or unique ID of the user to look up.

    Returns:
        Formatted details of the directory user.
    """
    result = await asyncio.to_thread(
        lambda: service.users()
        .get(userKey=user_key, viewType="domain_public")
        .execute()
    )

    return _format_directory_user(result)


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_list_directory_groups", service_type="admin")
async def admin_list_directory_groups(
    service: Resource,
    user_google_email: str,
    user_key: Optional[str] = None,
    max_results: int = 100,
    page_token: Optional[str] = None,
) -> str:
    """List groups in the Google Workspace domain directory. Requires admin privileges.

    Uses the Admin SDK Directory API.

    Args:
        user_google_email (str): The user's Google email address. Required.
        user_key (str): Optional email address or ID of a user. If provided, lists only groups
            that user belongs to. If not provided, lists all domain groups.
        max_results (int): Maximum number of results to return (1-200). Default 100.
        page_token (str): Token for pagination. Use the value from a previous response to get the next page.

    Returns:
        Formatted list of directory groups.
    """
    max_results = max(1, min(200, max_results))

    kwargs = {
        "customer": "my_customer",
        "maxResults": max_results,
    }

    if user_key:
        kwargs["userKey"] = user_key
    if page_token:
        kwargs["pageToken"] = page_token

    results = await asyncio.to_thread(
        lambda: service.groups().list(**kwargs).execute()
    )

    groups = results.get("groups", [])
    if not groups:
        if user_key:
            return f"No groups found for user {user_key}."
        return "No groups found in the domain."

    formatted_groups = []
    for group in groups:
        formatted_groups.append(_format_directory_group(group))

    output = f"Found {len(groups)} group(s):\n\n" + "\n---\n".join(formatted_groups)

    next_page_token = results.get("nextPageToken")
    if next_page_token:
        output += f"\n\n[More results available. Use page_token: {next_page_token}]"

    return output


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_get_directory_group", service_type="admin")
async def admin_get_directory_group(
    service: Resource,
    user_google_email: str,
    group_key: str,
) -> str:
    """Get details for a specific group in the Google Workspace domain directory. Requires admin privileges.

    Uses the Admin SDK Directory API.

    Args:
        user_google_email (str): The user's Google email address. Required.
        group_key (str): The email address or unique ID of the group to look up.

    Returns:
        Formatted details of the directory group.
    """
    result = await asyncio.to_thread(
        lambda: service.groups().get(groupKey=group_key).execute()
    )

    return _format_directory_group(result)


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_list_directory_group_members", service_type="admin")
async def admin_list_directory_group_members(
    service: Resource,
    user_google_email: str,
    group_key: str,
    max_results: int = 200,
    page_token: Optional[str] = None,
    roles: Optional[str] = None,
) -> str:
    """List members of a group in the Google Workspace domain directory. Requires admin privileges.

    Uses the Admin SDK Directory API.

    Args:
        user_google_email (str): The user's Google email address. Required.
        group_key (str): The email address or unique ID of the group.
        max_results (int): Maximum number of results to return (1-200). Default 200.
        page_token (str): Token for pagination. Use the value from a previous response to get the next page.
        roles (str): Optional comma-separated list of roles to filter by.
            Valid values: OWNER, MANAGER, MEMBER. Example: "OWNER,MANAGER".

    Returns:
        Formatted list of group members.
    """
    max_results = max(1, min(200, max_results))

    kwargs = {
        "groupKey": group_key,
        "maxResults": max_results,
    }

    if page_token:
        kwargs["pageToken"] = page_token
    if roles:
        kwargs["roles"] = roles

    results = await asyncio.to_thread(
        lambda: service.members().list(**kwargs).execute()
    )

    members = results.get("members", [])
    if not members:
        return f"No members found in group {group_key}."

    formatted_members = []
    for member in members:
        formatted_members.append(_format_group_member(member))

    output = f"Found {len(members)} member(s) in {group_key}:\n\n" + "\n---\n".join(
        formatted_members
    )

    next_page_token = results.get("nextPageToken")
    if next_page_token:
        output += f"\n\n[More results available. Use page_token: {next_page_token}]"

    return output


@server.tool()
@require_google_service("admin", "directory_read")
@handle_http_errors("admin_check_directory_group_membership", service_type="admin")
async def admin_check_directory_group_membership(
    service: Resource,
    user_google_email: str,
    group_key: str,
    member_key: str,
) -> str:
    """Check if a user is a member of a specific group. Requires admin privileges.

    Uses the Admin SDK Directory API.

    Args:
        user_google_email (str): The user's Google email address. Required.
        group_key (str): The email address or unique ID of the group.
        member_key (str): The email address or unique ID of the user to check.

    Returns:
        Whether the user is a member of the group, and their role if so.
    """
    try:
        result = await asyncio.to_thread(
            lambda: service.members()
            .get(groupKey=group_key, memberKey=member_key)
            .execute()
        )

        role = result.get("role", "MEMBER")
        status = result.get("status", "ACTIVE")
        return (
            f"Yes, {member_key} is a member of {group_key}.\n"
            f"Role: {role}\n"
            f"Status: {status}"
        )
    except Exception as e:
        error_str = str(e)
        if "404" in error_str or "notFound" in error_str.lower():
            return f"No, {member_key} is not a member of {group_key}."
        raise
