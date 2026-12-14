"""Query-string parameters of PortalAPI requests.

API Gateway hands a proxy event both `queryStringParameters` (the last value of each name) and
`multiValueQueryStringParameters` (every value). A parameter that may repeat is read from the
second, so `?state=ready&state=partial` and `?state=ready,partial` mean the same thing.

Every route declares the parameters it takes. A parameter a route does not take is refused
(`400 bad_query`) rather than ignored: a client that misspells `created_from` should learn that
its filter did nothing, not receive the whole library and believe it was filtered.
"""

from __future__ import annotations

from dataclasses import dataclass

from common import http

MAX_VALUE = 512        # characters in one parameter value
MAX_VALUES = 20        # values of one repeatable parameter, after splitting on commas


def bad(name: str, message: str) -> http.ApiError:
    return http.ApiError(400, "bad_query", f"{name}: {message}")


@dataclass(frozen=True)
class Query:
    """The query string of one request, as lists of values by name."""

    values: dict[str, list[str]]

    @classmethod
    def of(cls, event: dict) -> "Query":
        multi = event.get("multiValueQueryStringParameters") or {}
        single = event.get("queryStringParameters") or {}
        values: dict[str, list[str]] = {}
        for name in set(multi) | set(single):
            found = multi.get(name)
            if found is None:
                found = [single[name]] if single.get(name) is not None else []
            values[name] = [v if v is not None else "" for v in found]
        return cls(values)

    def only(self, *allowed: str) -> "Query":
        """Refuse any parameter outside `allowed`."""
        unknown = sorted(set(self.values) - set(allowed))
        if unknown:
            accepted = ", ".join(allowed) if allowed else "none"
            raise bad(unknown[0], f"not a parameter of this route (it takes: {accepted})")
        return self

    def text(self, name: str, default: str | None = None) -> str | None:
        found = self.values.get(name)
        if not found:
            return default
        if len(found) > 1:
            raise bad(name, "give it once")
        value = found[0].strip()
        if len(value) > MAX_VALUE:
            raise bad(name, f"at most {MAX_VALUE} characters")
        return value if value else default

    def words(self, name: str) -> list[str]:
        """Every value of a repeatable parameter, commas splitting values, duplicates dropped,
        in the order given."""
        out: list[str] = []
        for raw in self.values.get(name) or []:
            for part in raw.split(","):
                part = part.strip()
                if part and part not in out:
                    out.append(part)
        if len(out) > MAX_VALUES:
            raise bad(name, f"at most {MAX_VALUES} values")
        return out

    def choice(self, name: str, allowed: tuple[str, ...], default: str) -> str:
        value = self.text(name, default)
        if value not in allowed:
            raise bad(name, f"one of {', '.join(allowed)}")
        return value

    def choices(self, name: str, allowed: tuple[str, ...]) -> list[str]:
        values = self.words(name)
        for value in values:
            if value not in allowed:
                raise bad(name, f"{value!r} is not one of {', '.join(allowed)}")
        return values

    def integer(self, name: str, default: int, *, low: int, high: int) -> int:
        value = self.text(name)
        if value is None:
            return default
        try:
            number = int(value, 10)
        except ValueError:
            raise bad(name, "a whole number") from None
        if not low <= number <= high:
            raise bad(name, f"between {low} and {high}")
        return number

    def flag(self, name: str, default: bool) -> bool:
        value = self.text(name)
        if value is None:
            return default
        lowered = value.lower()
        if lowered in ("1", "true", "yes"):
            return True
        if lowered in ("0", "false", "no"):
            return False
        raise bad(name, "true or false")
