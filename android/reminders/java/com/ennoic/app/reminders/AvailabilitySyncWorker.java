package com.ennoic.app.reminders;
import android.content.Context;import androidx.annotation.NonNull;import androidx.work.*;import org.json.JSONObject;
public final class AvailabilitySyncWorker extends Worker {
 public AvailabilitySyncWorker(@NonNull Context c,@NonNull WorkerParameters p){super(c,p);}
 @NonNull @Override public Result doWork(){CallStore store=new CallStore(getApplicationContext());long generation=CallStore.generation();JSONObject state=store.read();if(!CallStore.enabled(state))return Result.success();try{CallApi.post(state,"/api/reminders/native/device/sync",new JSONObject().put("zone",java.util.TimeZone.getDefault().getID()).put("capabilities",CallSettingsActivity.capabilities(getApplicationContext())),true);}catch(CallApi.HttpFailure failure){if(failure.status==401&&store.clearIfCurrent(generation)!=null){CallConnectionService.disable(getApplicationContext());}}catch(Exception ignored){/* Fresh call authorization denies a mismatched zone until a future sync. */}return Result.success();}
}
