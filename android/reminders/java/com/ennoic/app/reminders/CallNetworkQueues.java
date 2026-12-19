package com.ennoic.app.reminders;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Dedicated bounded-concurrency lanes; renewal cannot queue ahead of Answer. */
final class CallNetworkQueues {
    final ExecutorService renewals=Executors.newSingleThreadExecutor();
    final ExecutorService answers=Executors.newSingleThreadExecutor();
    final ExecutorService reports=Executors.newSingleThreadExecutor();
    void shutdown() { renewals.shutdownNow();answers.shutdownNow();reports.shutdownNow(); }
}
