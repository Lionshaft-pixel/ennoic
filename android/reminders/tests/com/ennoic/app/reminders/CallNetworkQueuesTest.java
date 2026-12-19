package com.ennoic.app.reminders;

import org.junit.Test;
import static org.junit.Assert.*;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

public class CallNetworkQueuesTest {
    private void checkLane(boolean answer) throws Exception {
        CallNetworkQueues queues=new CallNetworkQueues();
        CountDownLatch busy=new CountDownLatch(2),release=new CountDownLatch(1);
        Runnable blocked=()->{busy.countDown();try{release.await();}catch(InterruptedException error){Thread.currentThread().interrupt();}};
        try {
            queues.reports.submit(blocked);
            if(answer)queues.renewals.submit(blocked);else queues.answers.submit(blocked);
            assertTrue(busy.await(2,TimeUnit.SECONDS));
            assertTrue((answer?queues.answers:queues.renewals).submit(()->true).get(2,TimeUnit.SECONDS));
        }finally{release.countDown();queues.shutdown();}
    }
    @Test public void slowRenewAndOldReportDoNotQueueAheadOfAnswer() throws Exception {checkLane(true);}
    @Test public void slowAnswerAndOldReportDoNotStarveLeaseRenewal() throws Exception {checkLane(false);}
}
