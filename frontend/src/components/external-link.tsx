interface ExternalLinkProps {
  href: string;
  children: string;
}

export function ExternalLink({ href, children }: ExternalLinkProps) {
  return (
    <a href={href} className="text-ink underline underline-offset-2">
      {children}
    </a>
  );
}
