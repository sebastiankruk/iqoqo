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
//
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearOfflineCache,
  enqueueOfflineBarcodeStub,
  flushOfflineBarcodeQueue,
  getOfflineBarcodeQueue,
} from "@/lib/capacitor/offline-cache";

describe("Offline barcode stub queue", () => {
  beforeEach(async () => {
    window.localStorage.clear();
    await clearOfflineCache("srv-1");
  });

  it("queues bare barcode stubs scoped by serverId and flushes with mutex", async () => {
    await enqueueOfflineBarcodeStub("9780140449136", {
      format_hint: "book",
      policy: "owned",
      serverId: "srv-1",
    });
    await enqueueOfflineBarcodeStub("5702017153032", {
      format_hint: "lego",
      policy: "wishlist",
      serverId: "srv-1",
    });

    const queue = await getOfflineBarcodeQueue("srv-1");
    expect(queue).toHaveLength(2);
    expect(queue[0].barcode).toBe("9780140449136");
    expect(queue[1].policy).toBe("wishlist");

    const otherServerQueue = await getOfflineBarcodeQueue("srv-2");
    expect(otherServerQueue).toHaveLength(0);

    let resolveSubmit!: () => void;
    const submitFn = vi.fn(
      () =>
        new Promise<void>(resolve => {
          resolveSubmit = resolve;
        })
    );

    const p1 = flushOfflineBarcodeQueue(submitFn, "srv-1");
    const p2 = flushOfflineBarcodeQueue(submitFn, "srv-1");
    await new Promise(r => setTimeout(r, 10));
    resolveSubmit();
    const [r1, r2] = await Promise.all([p1, p2]);

    expect(submitFn).toHaveBeenCalledTimes(1);
    expect(r1).toEqual({ synced: 2, failed: 0 });
    expect(r2).toEqual({ synced: 2, failed: 0 });
    expect(await getOfflineBarcodeQueue("srv-1")).toHaveLength(0);
  });

  it("preserves stubs added mid-flush and chunks batches to <= 100", async () => {
    for (let i = 0; i < 105; i++) {
      await enqueueOfflineBarcodeStub(`9780000000${String(i).padStart(3, "0")}`, {
        policy: "owned",
        serverId: "srv-1",
      });
    }

    const batchSizes: number[] = [];
    let addedMidFlush = false;
    const submitFn = vi.fn(async (batch: unknown[]) => {
      batchSizes.push(batch.length);
      if (!addedMidFlush) {
        addedMidFlush = true;
        await enqueueOfflineBarcodeStub("9789999999999", { policy: "wishlist", serverId: "srv-1" });
      }
    });

    const res = await flushOfflineBarcodeQueue(submitFn, "srv-1");
    expect(res).toEqual({ synced: 105, failed: 0 });
    expect(batchSizes).toEqual([100, 5]);

    const remaining = await getOfflineBarcodeQueue("srv-1");
    expect(remaining).toHaveLength(1);
    expect(remaining[0].barcode).toBe("9789999999999");
  });
});
