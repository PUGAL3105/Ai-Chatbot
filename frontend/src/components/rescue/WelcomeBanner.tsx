import React from "react";
import {
  HeroRobotIllustration,
  HeroTowTruckIllustration,
} from "./BrandIcons";

interface WelcomeBannerProps {
  userName?: string | null;
}

export const WelcomeBanner: React.FC<WelcomeBannerProps> = ({ userName }) => {
  const firstName = userName?.trim().split(/\s+/)[0];
  const greeting = firstName ? `Hello ${firstName}!! 👋` : "Hello!! 👋";

  return (
    <section className="rr-welcome-banner" aria-label="Welcome banner">
      <div className="rr-welcome-robot">
        <HeroRobotIllustration />
      </div>
      <div className="rr-welcome-content">
        <h2>{greeting}</h2>
        <h3>I&apos;m your Road Rescue AI Assistant.</h3>
        <p>
          Ask me anything about roadside assistance, bookings, or your account.
          I&apos;m here to help!
        </p>
      </div>
      <div className="rr-welcome-visual">
        <HeroTowTruckIllustration />
      </div>
    </section>
  );
};
