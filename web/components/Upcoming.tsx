// Henüz yapılmamış bölümler için dürüst bilgi kartı. Sahte veri göstermez.
export default function Upcoming({ title, phase, text }: { title: string; phase: string; text: string }) {
  return (
    <>
      <h1>{title}</h1>
      <p className="sub">{phase}</p>
      <div className="notice">{text}</div>
    </>
  );
}
