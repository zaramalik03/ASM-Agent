from urllib.parse import unquote, urlsplit

def reference_identity(reference, fhir_base_url=None):
    """Determine the resource type and ID from a FHIR reference string."""
    if not isinstance(reference, str):
        return None
    parsed = urlsplit(reference)

    if parsed.scheme or parsed.netloc:
        if not fhir_base_url:
            return None
        base_parsed = urlsplit(fhir_base_url)
        if parsed.scheme.lower() != base_parsed.scheme.lower() or parsed.netloc.lower() != base_parsed.netloc.lower():
            return None

        base_path = base_parsed.path.rstrip('/')
        if base_path:
            if not parsed.path.startswith(base_path + "/"):
                return None
            path = parsed.path[len(base_path) + 1:]
        else:
            path = parsed.path.lstrip("/")
    else:
        path = parsed.path.lstrip("/")

    parts = [unquote(part) for part in path.split("/") if part]

    if len(parts) == 2:
        resource_type, resource_id = parts
    elif len(parts) == 4 and parts[2] == "_history":
        resource_type, resource_id = parts[0], parts[1]
    else:
        return None

    if not resource_type or not resource_id:
        return None

    return resource_type, resource_id   


def resolve_reference(
    reference,
    by_type_and_id,
    by_full_url,
    fhir_base_url=None,
):
    """Resolve a FHIR reference to a resource using provided mappings."""
    resource = by_full_url.get(reference)
    if resource is not None:
        return {"status": "resolved", "resource": resource, "reason": None}

    identity = reference_identity(reference, fhir_base_url=fhir_base_url)
    if identity is None:
        return {"status": "unresolved", "resource": None, "reason": "invalid reference"}

    resource = by_type_and_id.get(identity)
    if resource is not None:
        return {"status": "resolved", "resource": resource, "reason": None}

    return {"status": "unresolved", "resource": None, "reason": "not found"}


def get_patient_for(
    resource,
    by_type_and_id,
    by_full_url,
    fhir_base_url=None,
):
    """Get the Patient resource associated with a given FHIR resource."""
    subject = resource.get("subject")
    reference = subject.get("reference") if isinstance(subject, dict) else None

    if not reference:
        return {
            "status": "unresolved",
            "resource": None,
            "reason": "Resource has no subject reference",
        }

    result = resolve_reference(
        reference,
        by_type_and_id,
        by_full_url,
        fhir_base_url,
    )

    if result["status"] == "resolved":
        patient = result["resource"]
        if patient.get("resourceType") != "Patient":
            return {
                "status": "unresolved",
                "resource": None,
                "reason": "Subject reference did not resolve to a Patient",
            }
    return result
