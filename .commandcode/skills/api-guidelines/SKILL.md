---
name: api-guidelines
description: API design patterns and conventions for this project
---

# API Guidelines

## Endpoint naming
- Use plural nouns: `/users`, `/posts`
- Use kebab-case: `/user-profiles`
- Version in URL: `/v1/users`

## Response format
```json
{
  "data": { ... },
  "meta": { "count": 10, "page": 1 }
}
```

## Error handling
- 400: Bad request (validation errors)
- 401: Unauthorized
- 403: Forbidden
- 404: Not found
- 500: Server error
