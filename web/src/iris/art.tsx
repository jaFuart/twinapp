import { Icon, Logo, ServiceLogo } from "./parts";

export function PhoneScreen() {
  return (
    <div className="pc-phone" aria-hidden="true">
      <div className="between">
        <Logo />
        <Icon name="Menu" size={16} />
      </div>
      <strong>Мои сайты</strong>
      {["Кинопоиск", "Яндекс", "Okko"].map((name) => (
        <div className="pc-phone-row" key={name}>
          <ServiceLogo name={name} />
          {name}
          <Icon name="ChevronRight" size={15} />
        </div>
      ))}
    </div>
  );
}
