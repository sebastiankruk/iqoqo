// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>

import { Suspense } from "react";
import { HouseholdJoinClient } from "@/components/household/household-join-client";

interface HouseholdJoinPageProps {
  params: Promise<{ token: string }>;
}

/** Generates static placeholder params for Capacitor static export builds. */
export function generateStaticParams() {
  return [{ token: "_placeholder" }];
}

/**
 * Household invite confirmation landing route (`/household/join/[token]`).
 *
 * @param props - Route params containing the single/multi-use invite token
 * @returns {Promise<JSX.Element>} Rendered invite confirmation page
 */
export default async function HouseholdJoinPage({ params }: HouseholdJoinPageProps) {
  const { token } = await params;
  return (
    <Suspense fallback={<div className="min-h-screen bg-background" />}>
      <HouseholdJoinClient token={token} />
    </Suspense>
  );
}
