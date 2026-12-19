package com.ennoic.app.reminders;
import android.content.BroadcastReceiver;import android.content.Context;import android.content.Intent;
import androidx.work.*;
public final class TimezoneChangedReceiver extends BroadcastReceiver {
 @Override public void onReceive(Context context,Intent intent){if(Intent.ACTION_TIMEZONE_CHANGED.equals(intent.getAction())&&CallStore.enabled(new CallStore(context).read()))WorkManager.getInstance(context).enqueueUniqueWork("ennoic-zone-sync",ExistingWorkPolicy.REPLACE,new OneTimeWorkRequest.Builder(AvailabilitySyncWorker.class).setConstraints(new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build());}
}
