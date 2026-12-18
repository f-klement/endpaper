import DeskPage, { type DeskPageProps } from "../DeskPage";
import { useBookDrop } from "../hooks";

/**
 * The desk a member's own session opens: the desk page with book drop mode
 * (ticket 852). A station mounts `DeskPage` itself, without it: it may not
 * date a return (owner, Q410), and through this split its screen never
 * reaches the route that reads the book drop day, which is no station route,
 * so a call from there would end the station's session.
 */
export default function MembersDesk(props: Omit<DeskPageProps, "bookDrop">) {
  const bookDrop = useBookDrop();
  return <DeskPage {...props} bookDrop={bookDrop} />;
}
