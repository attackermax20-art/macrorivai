package com.macroribai.android.ui;

import android.app.*;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.widget.*;
import com.macroribai.android.service.*;
import com.macroribai.android.update.*;
import com.macroribai.android.update.UpdateManager.UpdateInfo;
import java.io.File;
import java.util.Locale;

/** Visible-activity consent boundary. Automatic checking cannot call download or launch an installer. */
final class UpdateUi {
    private final Activity activity;
    private final Runnable stopSession;
    private final UpdateManager manager;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private TextView status;
    private Button download,install,cancel;
    private boolean resumed,forceOffer,installerLaunched;
    private Uri installGrant;
    private long offeredVersion=-1;
    private AlertDialog offer;
    private final Runnable listener=this::changed;
    private final Runnable idlePoll=new Runnable(){public void run(){if(!resumed)return;maybeOffer();handler.postDelayed(this,1500);}};
    UpdateUi(Activity activity,Runnable stopSession){this.activity=activity;this.stopSession=stopSession;manager=UpdateManager.get(activity);}
    void restore(Bundle saved){if(saved!=null){installerLaunched=saved.getBoolean("update_installer_launched",false);String uri=saved.getString("update_install_grant");if(uri!=null)installGrant=Uri.parse(uri);}}
    void save(Bundle saved){saved.putBoolean("update_installer_launched",installerLaunched);if(installGrant!=null)saved.putString("update_install_grant",installGrant.toString());}
    void clearViews(){status=null;download=install=cancel=null;}
    void resume(){
        resumed=true;UpdateWatch.get(activity).setAppVisible(true);
        if(installerLaunched){if(installGrant!=null)activity.revokeUriPermission(installGrant,Intent.FLAG_GRANT_READ_URI_PERMISSION);manager.clearInstallHandoff();installerLaunched=false;installGrant=null;}
        manager.addListener(listener);manager.check(false);changed();handler.post(idlePoll);
    }
    void pause(){resumed=false;UpdateWatch.get(activity).setAppVisible(false);manager.removeListener(listener);handler.removeCallbacks(idlePoll);if(offer!=null){offer.dismiss();offer=null;}}
    void destroy(){pause();handler.removeCallbacksAndMessages(null);}
    static String version(Activity activity){try{return activity.getPackageManager().getPackageInfo(activity.getPackageName(),0).versionName;}catch(Exception e){return "unknown";}}
    void page(LinearLayout parent){
        LinearLayout card=Ui.card(parent);Ui.title(card,"App updates");Ui.body(card,"Installed: "+version(activity));
        status=Ui.text(activity,"",14,Ui.INK);card.addView(status);
        Ui.body(card,"Checks on app open, internet reconnect and every 30 minutes while the app/capture session is active. Only update information is fetched automatically. Each APK download needs your approval.");
        Ui.button(card,"Check for updates now",()->{forceOffer=true;manager.check(true);changed();});
        download=Ui.button(card,"Review update / Download",()->showDownloadConsent(manager.snapshot().available));
        install=Ui.button(card,"Install downloaded update",this::confirmInstall);
        cancel=Ui.button(card,"Cancel download",manager::cancelDownload);
        LinearLayout source=Ui.card(parent);Ui.title(source,"Update source");
        Ui.body(source,"No hosting has been configured yet. When a release feed is ready, enter its HTTPS JSON link here, or bundle it into the next APK. This is a metadata link, not a direct APK link.");
        EditText url=new EditText(activity);url.setHint("https://your-host/updates/android.json");url.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);url.setSingleLine(true);url.setText(manager.feedUrl());source.addView(url);
        Ui.button(source,"Save update link",()->{
            try{manager.setFeedUrl(url.getText().toString().trim());offeredVersion=-1;forceOffer=false;changed();toast(manager.feedUrl().isEmpty()?"Update source cleared":"Update source saved");manager.check(false);}
            catch(IllegalArgumentException|IllegalStateException e){toast(e.getMessage());}
        });
        Ui.body(source,"Later postpones the offer for 24 hours. A failed or cancelled download never retries without another approval. Installation uses Android's confirmation screen and keeps the app's saved data.");
        changed();
    }
    private void changed(){
        if(!resumed)return;
        UpdateManager.State s=manager.snapshot();
        if(status!=null){
            String text=s.message;
            if(s.available!=null)text+="\nVersion "+s.available.versionName+" · "+size(s.available.sizeBytes);
            if(s.status==UpdateManager.Status.DOWNLOADING)text+="\n"+size(s.current)+" / "+size(s.total);
            status.setText(text);
        }
        boolean busy=s.status==UpdateManager.Status.CHECKING||s.status==UpdateManager.Status.DOWNLOADING||s.status==UpdateManager.Status.VERIFYING;
        if(download!=null)download.setEnabled(s.available!=null&&!busy&&s.status!=UpdateManager.Status.READY);
        if(install!=null)install.setEnabled(s.status==UpdateManager.Status.READY&&s.downloadedVerified);
        if(cancel!=null)cancel.setEnabled(s.status==UpdateManager.Status.DOWNLOADING);
        if(forceOffer&&s.status==UpdateManager.Status.ERROR){forceOffer=false;toast(s.message);}
        maybeOffer();
    }
    private void maybeOffer(){
        if(!resumed||activity.isFinishing()||activity.isDestroyed()||offer!=null||SessionState.running)return;
        UpdateManager.State s=manager.snapshot();
        if(s.status!=UpdateManager.Status.AVAILABLE||s.available==null)return;
        if(!forceOffer&&(offeredVersion==s.available.versionCode||UpdateWatch.deferred(activity,s.available.versionCode)))return;
        forceOffer=false;offeredVersion=s.available.versionCode;showDownloadConsent(s.available);
    }
    private void showDownloadConsent(UpdateInfo info){
        if(!resumed||info==null||offer!=null)return;
        UpdateManager.State s=manager.snapshot();
        if(s.status==UpdateManager.Status.CHECKING||s.status==UpdateManager.Status.DOWNLOADING||s.status==UpdateManager.Status.VERIFYING)return;
        if(s.status==UpdateManager.Status.READY){toast("The update is already downloaded. Choose Install when ready.");return;}
        String notes=info.notes.isEmpty()?"":("\n\nWhat's new\n"+info.notes);
        String host=Uri.parse(info.apkUrl).getHost();
        offer=new AlertDialog.Builder(activity).setTitle("Download Macroribai "+info.versionName+"?")
            .setMessage("Size: "+size(info.sizeBytes)+"\nSource: "+host+"\nUses your current internet connection, including mobile data."+notes)
            .setNegativeButton("Later",(d,w)->UpdateWatch.later(activity,info.versionCode))
            .setPositiveButton("Download",(d,w)->{
                // Only this explicit approval may initiate an APK transfer.
                offeredVersion=info.versionCode;manager.download(info);
            }).create();
        offeredVersion=info.versionCode;offer.setOnDismissListener(d->offer=null);offer.show();
    }
    private void confirmInstall(){
        UpdateManager.State s=manager.snapshot();if(!resumed||s.status!=UpdateManager.Status.READY||s.available==null)return;
        new AlertDialog.Builder(activity).setTitle("Install "+s.available.versionName+"?")
            .setMessage("The current capture/playback session will stop. Saved attacks stay on this phone. Android will ask you to confirm installation.")
            .setNegativeButton("Later",null).setPositiveButton("Continue",(d,w)->{
                stopSession.run();waitForInputIdle(SystemClock.elapsedRealtime()+5000);
            }).show();
    }
    private void waitForInputIdle(long deadline){
        if(!resumed)return;
        MacroAccessibilityService input=MacroAccessibilityService.instance();
        if(input!=null&&!input.isPlaybackIdle()){
            if(SystemClock.elapsedRealtime()<deadline){handler.postDelayed(()->waitForInputIdle(deadline),100);return;}
            toast("Playback is still finishing. Try Install again after it stops.");return;
        }
        if(!activity.getPackageManager().canRequestPackageInstalls()){
            try{activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+activity.getPackageName())));toast("Allow installation from Macroribai, return here, then tap Install again.");}
            catch(RuntimeException e){toast("Open Android settings to allow installing updates from Macroribai.");}return;
        }
        manager.verifyDownloaded(this::openInstaller);
    }
    private void openInstaller(File verified){
        if(!resumed)return;
        if(verified==null){toast(manager.snapshot().message);return;}
        try{
            if(!manager.markInstallHandoff()) {toast("Update is no longer ready. Check/download again.");return;}
            Uri uri=UpdateApkProvider.uri(activity);
            Intent intent=new Intent(Intent.ACTION_VIEW).setDataAndType(uri,"application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            intent.setClipData(ClipData.newRawUri("Macroribai update",uri));
            activity.startActivity(intent);installGrant=uri;installerLaunched=true;
        }catch(RuntimeException e){if(installGrant!=null)activity.revokeUriPermission(installGrant,Intent.FLAG_GRANT_READ_URI_PERMISSION);manager.clearInstallHandoff();toast("Android could not open the installer: "+e.getClass().getSimpleName());}
    }
    private static String size(long bytes){return bytes>=1024*1024?String.format(Locale.US,"%.1f MB",bytes/(1024.0*1024)):String.format(Locale.US,"%.1f KB",bytes/1024.0);}
    private void toast(String text){Toast.makeText(activity,text,Toast.LENGTH_LONG).show();}
}
