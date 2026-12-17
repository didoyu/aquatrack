export default function PageBreadcrumb({ section }) {
  return (
    <p className="eyebrow breadcrumb-row">
      <img className="breadcrumb-logo" src="/aquatrack-logo.png" alt="" aria-hidden="true" />
      <span>AQUATRACK · {section}</span>
    </p>
  );
}
