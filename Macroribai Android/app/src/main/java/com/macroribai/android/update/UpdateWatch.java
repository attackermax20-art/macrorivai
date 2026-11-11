package com.macroribai.android.update;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.*;
import android.os.*;
import com.macroribai.android.R;
import com.macroribai.android.ui.MainActivity;

/** Checks only while the app or its user-started capture session is active. Never downloads. */
public final class UpdateWatch {
    private static UpdateWatch instance;
    private static final long INTERVAL=30*60*1000L;
    private final Context context;
    private final UpdateManager updates;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private int clients;
    private boolean appVisible,registered;
    private Network validated;
    private long lastReconnectCheck;
    private final ConnectivityManager.NetworkCallback network=new ConnectivityManager.NetworkCallback(){
        @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities caps){
            handler.post(()->{
                if(clients<=0)return;
                if(!caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)){if(n.equals(validated))validated=null;return;}
                if(n.equals(validated))return;
                validated=n;long now=SystemClock.elapsedRealtime();
                if(lastReconnectCheck==0||now-lastReconnectCheck>=60000){lastReconnectCheck=now;updates.check(true);}
            });
        }
        @Override public void onLost(Network n){handler.post(()->{if(n.equals(validated))validated=null;});}
    };
    private final Runnable periodic=new Runnable(){public void run(){if(clients<=0)return;updates.check(false);handler.postDelayed(this,INTERVAL);}};
    private final Runnable changed=this::notifyIfNeeded;
    private UpdateWatch(Context context){this.context=context.getApplicationContext();updates=UpdateManager.get(context);}
    public static synchronized UpdateWatch get(Context context){if(instance==null)instance=new UpdateWatch(context);return instance;}
    public void retain(){
        if(clients++>0)return;
        updates.addListener(changed);
        try{context.getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(network);registered=true;}
        catch(RuntimeException ignored){registered=false;}
        handler.post(periodic);
    }
    public void release(){
        clients=Math.max(0,clients-1);if(clients>0)return;
        handler.removeCallbacks(periodic);updates.removeListener(changed);
        if(registered){try{context.getSystemService(ConnectivityManager.class).unregisterNetworkCallback(network);}catch(RuntimeException ignored){}registered=false;}validated=null;
    }
    public void setAppVisible(boolean visible){appVisible=visible;}
    public static boolean deferred(Context c,long version){
        return c.getSharedPreferences("update_ui",Context.MODE_PRIVATE).getLong("later_version",-1)==version
            && c.getSharedPreferences("update_ui",Context.MODE_PRIVATE).getLong("later_until",0)>System.currentTimeMillis();
    }
    public static void later(Context c,long version){
        c.getSharedPreferences("update_ui",Context.MODE_PRIVATE).edit().putLong("later_version",version)
            .putLong("later_until",System.currentTimeMillis()+24*60*60*1000L).apply();
    }
    private void notifyIfNeeded(){
        UpdateManager.State s=updates.snapshot();
        if(appVisible||s.available==null||deferred(context,s.available.versionCode)
            ||(s.status!=UpdateManager.Status.AVAILABLE&&s.status!=UpdateManager.Status.READY))return;
        android.content.SharedPreferences prefs=context.getSharedPreferences("update_ui",Context.MODE_PRIVATE);
        if(prefs.getLong("notified_version",-1)==s.available.versionCode)return;
        NotificationManager manager=context.getSystemService(NotificationManager.class);
        if(context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED||!manager.areNotificationsEnabled())return;
        manager.createNotificationChannel(new NotificationChannel("macro_updates","App updates",NotificationManager.IMPORTANCE_LOW));
        Intent open=new Intent(context,MainActivity.class).putExtra("open_updates",true).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent action=PendingIntent.getActivity(context,2100,open,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
        Notification note=new Notification.Builder(context,"macro_updates").setSmallIcon(R.drawable.ic_macro)
            .setContentTitle("Macroribai "+s.available.versionName+" available")
            .setContentText(s.status==UpdateManager.Status.READY?"Downloaded — open the app to choose Install":"Open the app to review. Download requires your permission.")
            .setContentIntent(action).setAutoCancel(true).build();
        manager.notify(2100,note);prefs.edit().putLong("notified_version",s.available.versionCode).apply();
    }
}
