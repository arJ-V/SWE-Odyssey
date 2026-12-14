import { can, rank, ROLES, type Me, type Membership, type Role } from "@workdock/shared";
import { http } from "../api/http";
import { membershipOf } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useMutation } from "../cache/useMutation";
import { useQuery } from "../cache/useQuery";

export function MembersPage({ ws, me }: { ws: string; me: Me }) {
  const members = useQuery(keys.membersList(ws), () => http.get<Membership[]>(`/api/w/${ws}/members`));
  const own = membershipOf(me, ws);
  const manager = Boolean(own && can(own.role, "members.manage"));
  const change = useMutation({
    request: (input: { userId: string; role: Role }) =>
      http.patch<Membership>(`/api/w/${ws}/members/${input.userId}`, { role: input.role }),
    invalidates: ["members.list"],
  });
  const assignable = ROLES.filter((role) => rank(role) <= rank(own?.role));

  return (
    <section className="page">
      <h1>Members</h1>
      <table aria-label="Members">
        <thead>
          <tr>
            <th>Name</th>
            <th>Email</th>
            <th>Role</th>
          </tr>
        </thead>
        <tbody>
          {(members.data ?? []).map((member) => (
            <tr key={member.id}>
              <td>{member.displayName}</td>
              <td>{member.email}</td>
              <td>
                {manager && rank(member.role) <= rank(own?.role) && member.userId !== me.id ? (
                  <select
                    aria-label={`Role of ${member.displayName}`}
                    value={member.role}
                    onChange={(event) => void change.run({ userId: member.userId, role: event.target.value as Role })}
                  >
                    {assignable.map((role) => (
                      <option key={role} value={role}>
                        {role}
                      </option>
                    ))}
                  </select>
                ) : (
                  member.role
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
